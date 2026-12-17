#!/usr/bin/env node
import * as cdk from "aws-cdk-lib";
import { ShaadiStack } from "../lib/shaadi-stack.js";

const app = new cdk.App();
const region = app.node.tryGetContext("region") ?? "ap-south-1";

new ShaadiStack(app, "ShaadiSeating", {
  env: { account: process.env.CDK_DEFAULT_ACCOUNT, region },
  description: "Shaadi Seating Solver (Winter Hacks 2026)",
});
