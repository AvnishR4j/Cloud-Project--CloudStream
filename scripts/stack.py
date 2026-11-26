"""Shared helper: read a deployed stack's outputs and physical resource names."""
import boto3


def outputs(stack: str) -> dict:
    cfn = boto3.client("cloudformation")
    desc = cfn.describe_stacks(StackName=stack)["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in desc.get("Outputs", [])}


def resource(stack: str, logical_id: str) -> str:
    cfn = boto3.client("cloudformation")
    return cfn.describe_stack_resource(StackName=stack, LogicalResourceId=logical_id)["StackResourceDetail"][
        "PhysicalResourceId"
    ]
