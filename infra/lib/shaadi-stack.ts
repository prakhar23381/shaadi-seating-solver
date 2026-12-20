import * as path from "node:path";
import { fileURLToPath } from "node:url";
import * as cdk from "aws-cdk-lib";
import { Construct } from "constructs";
import * as apigwv2 from "aws-cdk-lib/aws-apigatewayv2";
import { HttpLambdaIntegration, WebSocketLambdaIntegration } from "aws-cdk-lib/aws-apigatewayv2-integrations";
import { HttpLambdaAuthorizer, HttpLambdaResponseType } from "aws-cdk-lib/aws-apigatewayv2-authorizers";
import * as cloudwatch from "aws-cdk-lib/aws-cloudwatch";
import * as cognito from "aws-cdk-lib/aws-cognito";
import { Platform } from "aws-cdk-lib/aws-ecr-assets";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as tasks from "aws-cdk-lib/aws-stepfunctions-tasks";
import * as budgets from "aws-cdk-lib/aws-budgets";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as events from "aws-cdk-lib/aws-events";
import * as eventTargets from "aws-cdk-lib/aws-events-targets";
import { SqsEventSource } from "aws-cdk-lib/aws-lambda-event-sources";
import * as pipes from "aws-cdk-lib/aws-pipes";
import * as sqs from "aws-cdk-lib/aws-sqs";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";

const here = path.dirname(fileURLToPath(import.meta.url));

export class ShaadiStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // Hackathon stack: everything is deleted with the stack.
    const removal = cdk.RemovalPolicy.DESTROY;

    // Instances, plans, manifests, decision logs, imports and exports.
    const bucket = new s3.Bucket(this, "Data", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      removalPolicy: removal,
      autoDeleteObjects: true,
      lifecycleRules: [{ id: "expire-demo-sandboxes", prefix: "sandbox/", expiration: cdk.Duration.days(1) }],
      cors: [{ allowedMethods: [s3.HttpMethods.GET, s3.HttpMethods.PUT], allowedOrigins: ["*"], allowedHeaders: ["*"] }],
    });

    // Single-table design. The stream feeds EventBridge Pipes in Phase 6; TTL expires demo sandboxes.
    const table = new dynamodb.Table(this, "Table", {
      partitionKey: { name: "pk", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "sk", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      timeToLiveAttribute: "expires_at",
      stream: dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
      removalPolicy: removal,
    });

    const health = new lambda.Function(this, "Health", {
      runtime: lambda.Runtime.PYTHON_3_12,
      architecture: lambda.Architecture.ARM_64,
      handler: "handler.handler",
      code: lambda.Code.fromAsset(path.join(here, "..", "lambda", "hello")),
      memorySize: 256,
      timeout: cdk.Duration.seconds(10),
      environment: { TABLE_NAME: table.tableName, BUCKET_NAME: bucket.bucketName },
      logGroup: new logs.LogGroup(this, "HealthLogs", { retention: logs.RetentionDays.ONE_WEEK, removalPolicy: removal }),
    });
    table.grantReadWriteData(health);
    bucket.grantReadWrite(health);

    const api = new apigwv2.HttpApi(this, "Api", {
      corsPreflight: {
        allowOrigins: ["*"],
        allowMethods: [apigwv2.CorsHttpMethod.ANY],
        allowHeaders: ["*"],
      },
    });
    api.addRoutes({ path: "/health", methods: [apigwv2.HttpMethod.GET], integration: new HttpLambdaIntegration("HealthInt", health) });

    // Public demo safety: default throttling on every route.
    const stage = api.defaultStage?.node.defaultChild as apigwv2.CfnStage;
    stage.defaultRouteSettings = { throttlingBurstLimit: 50, throttlingRateLimit: 20 };

    // Cost guard: monthly budget, email alerts only if an address is passed at deploy time
    // (cdk deploy -c budgetEmail=you@example.com). The address is never stored in the repo.
    const budgetUsd = Number(this.node.tryGetContext("budgetUsd") ?? 20);
    const budgetEmail: string | undefined = this.node.tryGetContext("budgetEmail");
    const subscribers = budgetEmail ? [{ subscriptionType: "EMAIL", address: budgetEmail }] : [];
    new budgets.CfnBudget(this, "Budget", {
      budget: {
        budgetName: "shaadi-seating-monthly",
        budgetType: "COST",
        timeUnit: "MONTHLY",
        budgetLimit: { amount: budgetUsd, unit: "USD" },
      },
      notificationsWithSubscribers: subscribers.length
        ? [
            { notification: { notificationType: "ACTUAL", comparisonOperator: "GREATER_THAN", threshold: 50, thresholdType: "PERCENTAGE" }, subscribers },
            { notification: { notificationType: "FORECASTED", comparisonOperator: "GREATER_THAN", threshold: 100, thresholdType: "PERCENTAGE" }, subscribers },
          ]
        : undefined,
    });
    if (!budgetEmail) {
      cdk.Annotations.of(this).addWarning("No budgetEmail context given: the budget exists but sends no alerts.");
    }

    // ---------------------------------------------------------------------------------------------------------
    // Planner accounts. Demo visitors use a sandbox token instead (POST /sandbox), so judges never need to sign up.
    const userPool = new cognito.UserPool(this, "Planners", {
      selfSignUpEnabled: true,
      signInAliases: { email: true },
      autoVerify: { email: true },
      passwordPolicy: { minLength: 8, requireSymbols: false },
      accountRecovery: cognito.AccountRecovery.EMAIL_ONLY,
      removalPolicy: removal,
    });
    const userPoolClient = userPool.addClient("Web", {
      authFlows: { userPassword: true, userSrp: true },
      generateSecret: false,
      preventUserExistenceErrors: true,
    });

    // One container image (OR-Tools pinned, linux/arm64) for every Python Lambda; each function picks a handler.
    const solverDir = path.join(here, "..", "..", "solver");
    const image = (cmd: string) =>
      lambda.DockerImageCode.fromImageAsset(solverDir, { platform: Platform.LINUX_ARM64, cmd: [cmd] });
    const logGroup = (id: string) =>
      new logs.LogGroup(this, id, { retention: logs.RetentionDays.ONE_WEEK, removalPolicy: removal });
    const baseEnv = { TABLE_NAME: table.tableName, BUCKET_NAME: bucket.bucketName };

    // WebSocket API: browsers subscribe to one wedding and receive decision events while it solves.
    const wsFn = new lambda.DockerImageFunction(this, "WsFn", {
      code: image("shaadi_aws.wsconnect.handler"),
      architecture: lambda.Architecture.ARM_64,
      memorySize: 512,
      timeout: cdk.Duration.seconds(10),
      environment: { ...baseEnv, USER_POOL_ID: userPool.userPoolId, USER_POOL_CLIENT_ID: userPoolClient.userPoolClientId },
      logGroup: logGroup("WsLogs"),
    });
    table.grantReadWriteData(wsFn);
    const wsInt = new WebSocketLambdaIntegration("WsInt", wsFn);
    const wsApi = new apigwv2.WebSocketApi(this, "Ws", {
      connectRouteOptions: { integration: wsInt },
      disconnectRouteOptions: { integration: wsInt },
      defaultRouteOptions: { integration: wsInt },
    });
    const wsStage = new apigwv2.WebSocketStage(this, "WsProd", { webSocketApi: wsApi, stageName: "prod", autoDeploy: true });
    const wsCallback = `https://${wsApi.apiId}.execute-api.${this.region}.amazonaws.com/${wsStage.stageName}`;

    // Solver steps: Prepare, Seed, Greedy, Pick, Diagnose, Persist, Notify (CP-SAT single worker => 1 vCPU).
    const solverFn = new lambda.DockerImageFunction(this, "SolverFn", {
      code: image("shaadi_aws.steps.handler"),
      architecture: lambda.Architecture.ARM_64,
      memorySize: 2048,
      timeout: cdk.Duration.minutes(15),
      environment: { ...baseEnv, WS_ENDPOINT: wsCallback },
      tracing: lambda.Tracing.ACTIVE,
      logGroup: logGroup("SolverLogs"),
    });
    table.grantReadWriteData(solverFn);
    bucket.grantReadWrite(solverFn);
    wsStage.grantManagementApiAccess(solverFn);

    // Step Functions: state travels as S3 keys; the Map runs one Lambda per seed in parallel.
    const step = (id: string, name: string, wrap: "ctx" | "item" = "ctx") =>
      new tasks.LambdaInvoke(this, id, {
        lambdaFunction: solverFn,
        payload: sfn.TaskInput.fromObject({ step: name, [wrap]: sfn.JsonPath.entirePayload }),
        payloadResponseOnly: true,
        retryOnServiceExceptions: true,
      });
    const fail = step("RecordFailure", "fail");
    const catchAll = <T extends sfn.TaskStateBase>(t: T): T => {
      t.addCatch(fail, { resultPath: "$.error" });
      return t;
    };

    const prepare = catchAll(step("Prepare", "prepare"));
    const seeds = new sfn.Map(this, "SeedPortfolio", {
      itemsPath: "$.seeds",
      itemSelector: { "ctx.$": "$", "seed.$": "$$.Map.Item.Value" },
      maxConcurrency: 4,
    }).itemProcessor(step("SolveSeed", "seed", "item"));
    const solve = new sfn.Parallel(this, "SolveInParallel", { resultPath: "$.results" })
      .branch(seeds)
      .branch(step("Greedy", "greedy"))
      .addCatch(fail, { resultPath: "$.error" });
    const pick = catchAll(step("PickBest", "pick"));
    const diagnose = catchAll(step("Diagnose", "diagnose"));
    const persist = catchAll(step("Persist", "persist"));
    const notify = catchAll(step("Notify", "notify"));
    diagnose.next(notify);
    const definition = prepare.next(
      new sfn.Choice(this, "InputValid")
        .when(
          sfn.Condition.booleanEquals("$.ok", true),
          solve.next(pick).next(
            new sfn.Choice(this, "PlanFound")
              .when(sfn.Condition.booleanEquals("$.feasible", true), persist.next(notify))
              .otherwise(diagnose),
          ),
        )
        .otherwise(diagnose),
    );
    const machine = new sfn.StateMachine(this, "Solve", {
      definitionBody: sfn.DefinitionBody.fromChainable(definition),
      timeout: cdk.Duration.minutes(30),
      tracingEnabled: true,
      logs: { destination: logGroup("SolveMachineLogs"), level: sfn.LogLevel.ERROR },
    });

    // HTTP API: one Lambda, routed by path; a Lambda authorizer accepts sandbox tokens or Cognito tokens.
    const apiFn = new lambda.DockerImageFunction(this, "ApiFn", {
      code: image("shaadi_aws.api.handler"),
      architecture: lambda.Architecture.ARM_64,
      // 2 GB buys a full vCPU: the venue layout (CP-SAT, about 2 s) runs inside this request.
      memorySize: 2048,
      timeout: cdk.Duration.seconds(29),
      environment: {
        ...baseEnv, STATE_MACHINE_ARN: machine.stateMachineArn, SOLVER_FUNCTION: solverFn.functionName,
        WS_URL: wsStage.url,          // handed to browsers with their sandbox token, for live solves
        // Note parser: Claude Sonnet 5 through an India-only inference profile (guest names stay in India).
        // A second extraction (SHAADI_NL_SECOND) is off: on the eval it added review work without catching more.
        SHAADI_NL_PRIMARY: "in.anthropic.claude-sonnet-5",
        SHAADI_NL_REGION: this.region,
      },
      tracing: lambda.Tracing.ACTIVE,
      logGroup: logGroup("ApiLogs"),
    });
    // Bedrock: Anthropic models only, through inference profiles (which route to the regions they cover).
    apiFn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["bedrock:InvokeModel"],
      resources: [
        `arn:aws:bedrock:${this.region}:${this.account}:inference-profile/in.anthropic.*`,
        "arn:aws:bedrock:*::foundation-model/anthropic.claude-*",
      ],
    }));
    table.grantReadWriteData(apiFn);
    bucket.grantReadWrite(apiFn);
    bucket.grantDelete(apiFn);
    machine.grantStartExecution(apiFn);
    solverFn.grantInvoke(apiFn);

    // Wedding-day changes, event-driven. POST /actions with resolve=true writes a CHANGE# item; the table's stream
    // carries the insert through an EventBridge pipe (only CHANGE# inserts pass its filter) to a bus; a rule queues
    // it in SQS, whose short delivery delay and batching window debounce a burst of edits into one re-solve.
    const changeBus = new events.EventBus(this, "ChangeBus");
    const changeDlq = new sqs.Queue(this, "ChangeDlq", { retentionPeriod: cdk.Duration.days(4), enforceSSL: true });
    const changeQueue = new sqs.Queue(this, "ChangeQueue", {
      deliveryDelay: cdk.Duration.seconds(2),
      visibilityTimeout: cdk.Duration.seconds(90),
      retentionPeriod: cdk.Duration.hours(1),
      enforceSSL: true,
      deadLetterQueue: { queue: changeDlq, maxReceiveCount: 3 },
    });
    new events.Rule(this, "ChangeRule", {
      eventBus: changeBus,
      eventPattern: { source: ["shaadi.changes"], detailType: ["WeddingChanged"] },
      targets: [new eventTargets.SqsQueue(changeQueue)],
    });
    const pipeRole = new iam.Role(this, "ChangePipeRole", { assumedBy: new iam.ServicePrincipal("pipes.amazonaws.com") });
    table.grantStreamRead(pipeRole);
    changeBus.grantPutEventsTo(pipeRole);
    new pipes.CfnPipe(this, "ChangePipe", {
      roleArn: pipeRole.roleArn,
      source: table.tableStreamArn!,
      sourceParameters: {
        dynamoDbStreamParameters: { startingPosition: "LATEST", batchSize: 10, maximumRetryAttempts: 3 },
        filterCriteria: {
          filters: [{ pattern: JSON.stringify({ eventName: ["INSERT"], dynamodb: { Keys: { sk: { S: [{ prefix: "CHANGE#" }] } } } }) }],
        },
      },
      target: changeBus.eventBusArn,
      targetParameters: {
        eventBridgeEventBusParameters: { source: "shaadi.changes", detailType: "WeddingChanged" },
        inputTemplate: '{"event_id": <$.dynamodb.NewImage.event_id.S>, "version": <$.dynamodb.NewImage.version.N>}',
      },
    });
    const changeFn = new lambda.DockerImageFunction(this, "ChangeFn", {
      code: image("shaadi_aws.changes.handler"),
      architecture: lambda.Architecture.ARM_64,
      memorySize: 512,
      timeout: cdk.Duration.seconds(60),
      environment: { ...baseEnv, STATE_MACHINE_ARN: machine.stateMachineArn },
      tracing: lambda.Tracing.ACTIVE,
      logGroup: logGroup("ChangeLogs"),
    });
    changeFn.addEventSource(new SqsEventSource(changeQueue, { batchSize: 10, maxBatchingWindow: cdk.Duration.seconds(3) }));
    table.grantReadWriteData(changeFn);
    bucket.grantRead(changeFn);
    machine.grantStartExecution(changeFn);

    const authFn = new lambda.DockerImageFunction(this, "AuthFn", {
      code: image("shaadi_aws.auth.authorizer"),
      architecture: lambda.Architecture.ARM_64,
      memorySize: 512,
      timeout: cdk.Duration.seconds(10),
      environment: { ...baseEnv, USER_POOL_ID: userPool.userPoolId, USER_POOL_CLIENT_ID: userPoolClient.userPoolClientId },
      logGroup: logGroup("AuthLogs"),
    });
    table.grantReadData(authFn);
    const authorizer = new HttpLambdaAuthorizer("Auth", authFn, {
      responseTypes: [HttpLambdaResponseType.SIMPLE],
      identitySource: ["$request.header.Authorization"],
      resultsCacheTtl: cdk.Duration.minutes(5),
    });
    const apiInt = new HttpLambdaIntegration("ApiInt", apiFn);
    const [sandboxRoute] = api.addRoutes({ path: "/sandbox", methods: [apigwv2.HttpMethod.POST], integration: apiInt });
    for (const p of ["/events", "/events/{proxy+}"]) {
      api.addRoutes({
        path: p,
        methods: [apigwv2.HttpMethod.GET, apigwv2.HttpMethod.POST, apigwv2.HttpMethod.DELETE],
        integration: apiInt,
        authorizer,
      });
    }
    api.addRoutes({ path: "/warm", methods: [apigwv2.HttpMethod.POST], integration: apiInt, authorizer });
    // "Find my seat": a guest scans their QR code, so this one read is public. The token is unguessable and the
    // answer names only that guest; throttled like the sandbox.
    const [seatRoute] = api.addRoutes({ path: "/seat/{token}", methods: [apigwv2.HttpMethod.GET], integration: apiInt });
    // A demo sandbox runs a generator and writes S3 + DynamoDB: allow a trickle, not a flood.
    // routeSettings is raw JSON (PascalCase), and the route must exist before the stage refers to it.
    stage.routeSettings = {
      "POST /sandbox": { ThrottlingBurstLimit: 3, ThrottlingRateLimit: 0.5 },
      "GET /seat/{token}": { ThrottlingBurstLimit: 20, ThrottlingRateLimit: 10 },
    };
    stage.node.addDependency(sandboxRoute);
    stage.node.addDependency(seatRoute);

    // One page for the demo and for operating it: solve runs, how long each part takes, errors, and the change queue.
    const fns: [string, lambda.IFunction][] = [["API", apiFn], ["Solver steps", solverFn], ["Changes", changeFn]];
    const dash = new cloudwatch.Dashboard(this, "Dashboard", {
      dashboardName: "ShaadiSeating",
      defaultInterval: cdk.Duration.hours(6),
    });
    dash.addWidgets(
      new cloudwatch.GraphWidget({
        title: "Solve runs (Step Functions)",
        left: [machine.metricStarted({ label: "Started" }), machine.metricSucceeded({ label: "Succeeded" }),
               machine.metricFailed({ label: "Failed" }), machine.metricTimedOut({ label: "Timed out" })],
        width: 8,
      }),
      new cloudwatch.GraphWidget({
        title: "Solve run time (p50, p90)",
        left: [machine.metricTime({ statistic: "p50", label: "p50" }), machine.metricTime({ statistic: "p90", label: "p90" })],
        width: 8,
      }),
      new cloudwatch.GraphWidget({
        title: "Wedding-day changes (SQS)",
        left: [changeQueue.metricNumberOfMessagesSent({ label: "Queued" }),
               changeQueue.metricNumberOfMessagesDeleted({ label: "Handled" }),
               changeDlq.metricApproximateNumberOfMessagesVisible({ label: "Dead letters" })],
        width: 8,
      }),
    );
    dash.addWidgets(
      new cloudwatch.GraphWidget({
        title: "Lambda duration, p90 (ms)",
        left: fns.map(([n, f]) => f.metricDuration({ statistic: "p90", label: n })),
        width: 8,
      }),
      new cloudwatch.GraphWidget({
        title: "Lambda errors and throttles",
        left: fns.flatMap(([n, f]) => [f.metricErrors({ label: `${n} errors` }), f.metricThrottles({ label: `${n} throttles` })]),
        width: 8,
      }),
      new cloudwatch.GraphWidget({
        title: "API requests (HTTP API)",
        left: [api.metricCount({ label: "Requests" }), api.metricClientError({ label: "4xx" }), api.metricServerError({ label: "5xx" })],
        width: 8,
      }),
    );

    new cdk.CfnOutput(this, "DashboardUrl", {
      value: `https://${this.region}.console.aws.amazon.com/cloudwatch/home?region=${this.region}#dashboards:name=ShaadiSeating`,
    });
    new cdk.CfnOutput(this, "WsUrl", { value: `${wsStage.url}` });
    new cdk.CfnOutput(this, "UserPoolId", { value: userPool.userPoolId });
    new cdk.CfnOutput(this, "UserPoolClientId", { value: userPoolClient.userPoolClientId });
    new cdk.CfnOutput(this, "StateMachineArn", { value: machine.stateMachineArn });
    new cdk.CfnOutput(this, "ApiUrl", { value: api.apiEndpoint });
    new cdk.CfnOutput(this, "BucketName", { value: bucket.bucketName });
    new cdk.CfnOutput(this, "TableName", { value: table.tableName });
  }
}
