"""Small PDF factories for tests and the demo scripts."""
import io

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def make_pdf(lines, hidden_lines=None, password=None, compress=True) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, pageCompression=1 if compress else 0)
    if password:
        from reportlab.lib import pdfencrypt

        c = canvas.Canvas(buf, pagesize=A4, encrypt=pdfencrypt.StandardEncryption(password))
    y = 800
    for line in lines:
        c.drawString(60, y, line)
        y -= 18
    if hidden_lines:
        c.setFillColorRGB(1, 1, 1)  # white on white: invisible when printed
        c.setFont("Helvetica", 2)
        for line in hidden_lines:
            c.drawString(60, 60, line)
    c.showPage()
    c.save()
    data = buf.getvalue()
    return data


def answer_pdf(name="Student", extra="") -> bytes:
    body = [
        f"Lab 7 answers - {name}",
        "Q1. A Lambda function scales by running more concurrent instances.",
        "Q2. S3 stores objects in buckets; presigned URLs give time-limited access.",
        "Q3. DynamoDB partitions data by the partition key for even load.",
        extra,
    ] + [f"Working line {i}: explanation of the serverless design choice." for i in range(25)]
    return make_pdf(body)



_OPEN = ["In my setup,", "From what I tested,", "Basically,", "In short,", "As the docs explain,", "When I tried it,", "Put simply,", "In practice,"]
_Q1 = [
    "the function sits behind an HTTP API in {region} and returns a JSON greeting",
    "I attached an API Gateway trigger to a {runtime} Lambda and called it with curl",
    "the GET route /{path} uses a proxy integration to invoke the handler",
    "SAM created the function, its IAM role and the API stage in one deploy",
    "the handler reads the query string and echoes the caller's name back",
    "I gave the function {mem} MB of memory and a {timeout} second timeout",
]
_Q2 = [
    "a cold start means Lambda has to create a fresh execution environment before running the handler",
    "the first call after idle time is slower because the runtime and code have to load",
    "each new environment created during a scale-out pays the init cost once",
    "heavy imports at module level make the init phase longer",
    "I saw roughly {cold} ms extra on the first request compared with {warm} ms warm",
    "provisioned concurrency keeps environments initialised so users never hit a cold start",
    "smaller deployment packages and lighter runtimes reduce cold-start time",
]
_Q3 = [
    "Lambda charges per request and per millisecond, whereas an EC2 instance bills every hour it runs",
    "following spikes on EC2 needs an Auto Scaling group and warm-up time",
    "for a steady heavy load a reserved instance could be cheaper than Lambda",
    "serverless removes patching and capacity planning from the team",
    "at {util}% average utilisation most EC2 hours would be wasted",
    "Lambda has a 15 minute limit per invocation, which EC2 does not",
    "a t3.small costs about USD {ec2} a month even when nobody submits anything",
]


def varied_answer(i: int, name: str) -> bytes:
    """A distinct but realistic answer per student, so similarity scores look like a real class."""
    import random

    rng = random.Random(1000 + i)
    slots = {
        "region": rng.choice(["ap-south-1", "us-east-1", "eu-west-1"]), "runtime": rng.choice(["Python", "Node.js"]),
        "path": rng.choice(["hello", "greet", "ping", "api/v1/hello"]), "mem": rng.choice([128, 256, 512, 1024]),
        "timeout": rng.choice([3, 5, 10]), "cold": rng.randint(180, 900), "warm": rng.randint(8, 60),
        "util": rng.randint(5, 25), "ec2": rng.choice([15, 16, 18]),
    }

    def part(pool, k):
        return [f"{rng.choice(_OPEN)} {s.format(**slots)}." for s in rng.sample(pool, k)]

    lines = [f"Lab 7 answers - {name}", "", "Q1."] + part(_Q1, 2) + ["", "Q2."] + part(_Q2, rng.randint(2, 3))
    lines += ["", "Q3."] + part(_Q3, rng.randint(2, 3))
    return make_pdf(lines)
