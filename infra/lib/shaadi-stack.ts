import * as path from "node:path";
import { fileURLToPath } from "node:url";
import * as cdk from "aws-cdk-lib";
import { Construct } from "constructs";
import * as apigwv2 from "aws-cdk-lib/aws-apigatewayv2";
import { HttpLambdaIntegration } from "aws-cdk-lib/aws-apigatewayv2-integrations";
import * as budgets from "aws-cdk-lib/aws-budgets";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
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

    new cdk.CfnOutput(this, "ApiUrl", { value: api.apiEndpoint });
    new cdk.CfnOutput(this, "BucketName", { value: bucket.bucketName });
    new cdk.CfnOutput(this, "TableName", { value: table.tableName });
  }
}
