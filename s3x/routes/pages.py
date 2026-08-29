"""HTML page routes. Pages render the shell; data loads via /api endpoints."""

from __future__ import annotations

from flask import Blueprint, redirect, render_template, request

pages_bp = Blueprint("pages", __name__)

# nav definition shared with base template
NAV = [
    ("overview", [
        ("Dashboard", "/dashboard", "grid"),
        ("Buckets", "/buckets", "bucket"),
        ("Objects", "/objects", "file"),
        ("Inventory", "/inventory", "list"),
    ]),
    ("governance", [
        ("Security", "/security", "shield"),
        ("Policies", "/policies", "policy"),
        ("Encryption", "/encryption", "lock"),
        ("Lifecycle", "/lifecycle", "cycle"),
        ("Replication", "/replication", "copy"),
    ]),
    ("operations", [
        ("Recovery", "/recovery", "undo"),
        ("Migration", "/migrations", "move"),
        ("Transfers", "/transfers", "swap"),
        ("Batch Operations", "/batch", "layers"),
        ("Jobs", "/jobs", "activity"),
    ]),
    ("insights", [
        ("Performance", "/performance", "zap"),
        ("Cost Analysis", "/cost", "dollar"),
        ("Reports", "/reports", "doc"),
        ("Settings", "/settings", "gear"),
    ]),
]


def page(template: str, title: str, active: str, **ctx):
    return render_template(template, nav=NAV, title=title, active=active, **ctx)


@pages_bp.route("/")
def index():
    return redirect("/dashboard")


@pages_bp.route("/dashboard")
def dashboard():
    return page("dashboard.html", "Dashboard", "/dashboard")


@pages_bp.route("/buckets")
def buckets():
    return page("buckets.html", "Buckets", "/buckets")


@pages_bp.route("/bucket/<bucket>")
def bucket_detail(bucket):
    return page("bucket_detail.html", bucket, "/buckets", bucket=bucket,
                tab=request.args.get("tab", "overview"))


@pages_bp.route("/bucket/<bucket>/objects")
def bucket_objects(bucket):
    return page("object_browser.html", f"{bucket} — Objects", "/objects",
                bucket=bucket, prefix=request.args.get("prefix", ""))


@pages_bp.route("/objects")
def objects():
    return page("object_browser.html", "Object Browser", "/objects",
                bucket=request.args.get("bucket", ""), prefix=request.args.get("prefix", ""))


@pages_bp.route("/object")
def object_detail():
    return page("object_detail.html", "Object", "/objects",
                bucket=request.args.get("bucket", ""),
                key=request.args.get("key", ""),
                version=request.args.get("version", ""))


@pages_bp.route("/versions")
def versions():
    return page("versions.html", "Version History", "/objects",
                bucket=request.args.get("bucket", ""),
                prefix=request.args.get("prefix", request.args.get("key", "")))


@pages_bp.route("/inventory")
def inventory():
    return page("inventory.html", "Inventory", "/inventory",
                run=request.args.get("run", ""))


@pages_bp.route("/security")
def security():
    return page("security.html", "Security Center", "/security",
                scan=request.args.get("scan", ""), q=request.args.get("q", ""))


@pages_bp.route("/policies")
def policies():
    return page("policies.html", "Policy Analyzer", "/policies",
                bucket=request.args.get("bucket", ""))


@pages_bp.route("/policy/analyze")
def policy_analyze():
    return redirect("/policies")


@pages_bp.route("/encryption")
def encryption():
    return page("encryption.html", "Encryption Center", "/encryption")


@pages_bp.route("/lifecycle")
def lifecycle():
    return page("lifecycle.html", "Lifecycle", "/lifecycle",
                bucket=request.args.get("bucket", ""))


@pages_bp.route("/replication")
def replication():
    return page("replication.html", "Replication", "/replication")


@pages_bp.route("/recovery")
def recovery():
    return page("recovery.html", "Recovery Center", "/recovery",
                plan=request.args.get("plan", ""))


@pages_bp.route("/migrations")
@pages_bp.route("/migration")
def migrations():
    return page("migration.html", "Migration Center", "/migrations")


@pages_bp.route("/transfers")
def transfers():
    return page("transfers.html", "Transfers", "/transfers")


@pages_bp.route("/batch")
def batch():
    return page("batch.html", "Batch Operations", "/batch")


@pages_bp.route("/jobs")
def jobs():
    return page("jobs.html", "Job Center", "/jobs", job=request.args.get("job", ""))


@pages_bp.route("/checksums")
def checksums():
    return page("checksums.html", "Checksum Engine", "/objects",
                bucket=request.args.get("bucket", ""), key=request.args.get("key", ""))


@pages_bp.route("/performance")
def performance():
    return page("performance.html", "Performance Lab", "/performance")


@pages_bp.route("/cost")
def cost():
    return page("cost.html", "Cost Analysis", "/cost")


@pages_bp.route("/reports")
def reports():
    return page("reports.html", "Reports", "/reports", report=request.args.get("report", ""))


@pages_bp.route("/settings")
def settings():
    return page("settings.html", "Settings", "/settings")
