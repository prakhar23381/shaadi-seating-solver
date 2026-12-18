# One image for every Python Lambda (solver steps, HTTP API, authorizer, WebSocket); CDK picks the handler.
FROM public.ecr.aws/lambda/python:3.12
COPY requirements-lambda.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements-lambda.txt -t ${LAMBDA_TASK_ROOT}
COPY shaadi ${LAMBDA_TASK_ROOT}/shaadi
COPY shaadi_aws ${LAMBDA_TASK_ROOT}/shaadi_aws
CMD ["shaadi_aws.steps.handler"]
