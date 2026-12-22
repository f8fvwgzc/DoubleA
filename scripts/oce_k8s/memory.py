"""What the installer notes in the cluster (ConfigMap oce-system/oce-release): which OpenClaw Enterprise runs, and with
which inputs it was installed. So a run from another computer, or one that lacks an input, cannot quietly turn this
installation into another one."""

import os

from kube import Kube, Stop, env, say

OCE, NAME = "oce-system", "oce-release"
# settings of oce-svc that oce-k8s.env may hold: marked in services/oce-svc/docs/OCE-API.md#settings
SETTINGS = ("OCE_EGRESS_ALLOW_HOSTS", "AUTHZ_URL", "AUTHZ_ON_ERROR", "OPENAI_BASE_URL", "OPENAI_MODELS", "OCE_MAX_TASKS_PER_GROUP",
            "OCE_MAX_PARALLEL_TASKS", "OCE_MAX_ACTIVE_GROUPS", "OCE_MAX_QUEUED_RUNS", "OCE_MAX_STREAMS", "OCE_TASK_KEEP_DAYS", "OCE_WORKERS",
            "OCE_MAX_RUNNING_AGENTS", "OCE_AGENT_IDLE_S", "OCE_DEPLOY_WAIT_S", "OCE_DEPLOY_TIMEOUT_S", "APPROVAL_TIMEOUT_S", "SANDBOX_IMAGES",
            "SANDBOX_CPUS", "SANDBOX_MEMORY", "SANDBOX_MAX_CPUS", "SANDBOX_MAX_MEMORY", "SANDBOX_DISK", "SANDBOX_PULL_SECRET", "WORK_SVC_URL",
            "SLACK_API_URL")  # fmt: skip
# taken from the note when they are not given; a name that is given empty counts as given, and means the default
RECALLED = ("OCE_DOMAIN", "OCE_ADMIN_EMAIL", "OCE_DATA", "OCE_EDGE", "OCE_HTTPS_PORT", "OCE_TLS_ISSUER", "OCE_POD_CIDRS",
            "OCE_INGRESS_PODS", "OCE_INGRESS_PRESET", "OCC_DATABASE_CIDRS", "OCE_CHANNEL", "OCE_PLATFORM", "OCE_STORAGE_CLASS",
            "OCE_AGENT_NODES", "OCE_CONTROL_NODES", "OCE_PODS_PER_NAMESPACE", "OCE_INSTALLATION_NAME", "OCE_CLUSTER_NAME",
            "OCE_SVC_IMAGE", "OCE_SVC_PULL_SECRET", "OCE_SVC_REPLICAS", "OCE_SVC_MEMORY", "OCE_RUNS_STORAGE_CLASS", "OCE_RUNS_SIZE",
            "SANDBOX_IMAGE", "OCE_SANDBOX_DENY_CIDRS", "OCE_DNS_CIDRS", *SETTINGS)  # fmt: skip
DEFAULTS = {"OCE_DATA": "bundled", "OCE_EDGE": "gateway", "OCE_HTTPS_PORT": "443"}


def remembered(kube: Kube) -> dict[str, str]:
    return (kube.get("configmap", NAME, "-n", OCE) or {}).get("data") or {}


def remember(kube: Kube, **more: str) -> None:
    kube.apply({"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": NAME, "namespace": OCE},
                "data": remembered(kube) | more})  # fmt: skip


def installed(saved: dict[str, str]) -> bool:
    """OCE's first start has ended well: its database is in use from then on."""
    return bool(saved.get("started") or saved.get("applied") or saved.get("servicePrincipalId"))


def recall(kube: Kube, tell: bool = False) -> dict[str, str]:
    saved, taken = remembered(kube), []
    for name in RECALLED:
        if name in saved and name not in os.environ:
            os.environ[name] = saved[name]
            if (
                saved[name] != DEFAULTS.get(name, "") and name != "OCE_POD_CIDRS"
            ):  # that one `up` finds by itself
                taken.append(name)
    if tell and taken:
        say(
            f"not given, so as installed: {', '.join(taken)} (`NAME=` with nothing after it takes the default)"
        )
    return saved


def keep_inputs(kube: Kube, saved: dict[str, str]) -> None:
    """Refuse what would make another installation of this one, then note the inputs."""
    now = {name: env(name, DEFAULTS.get(name, "")) for name in RECALLED}
    meant = {n.strip() for n in env("OCE_CHANGE").split(",")}
    if installed(saved):
        for name, why in (
            ("OCE_DOMAIN", "the Console and all agents move to other addresses"),
            (
                "OCE_DATA",
                "OpenClaw Enterprise and oce-svc would start with other databases; nothing is copied",
            ),
        ):
            if name in saved and saved[name] != now[name] and name not in meant:
                raise Stop(f"{name} is '{now[name]}', but this cluster was installed with '{saved[name]}': {why}.\n"
                           f"Is it the right cluster ({kube.context})? If you mean it, run again with OCE_CHANGE={name}")  # fmt: skip
        if saved.get("OCE_ADMIN_EMAIL", now["OCE_ADMIN_EMAIL"]) != now["OCE_ADMIN_EMAIL"]:
            raise Stop(f"OCE_ADMIN_EMAIL is '{now['OCE_ADMIN_EMAIL']}', but the first administrator is '{saved['OCE_ADMIN_EMAIL']}'. "
                       "OCE never changes that one: set it back and add other people in the Console")  # fmt: skip
    remember(kube, **{name: v for name, v in now.items() if v or name in saved})
