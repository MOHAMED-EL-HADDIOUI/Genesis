"""Terraform file generation + offline validation + policy checks (C3).

``generate()`` renders modules/envs/vars/outputs/backend/provider blocks as a
``{path: content}`` files dict. ``validate_hcl()`` runs offline sanity checks
(balanced braces/parens, required blocks). Live ``terraform fmt / validate /
plan`` run via subprocess only when the binary is present; otherwise they
SKIP honestly with a reason.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

SUPPORTED_PROVIDERS = ("aws", "azure", "gcp")

_TERRAFORM_BLOCK = 'terraform {\n  required_version = ">= 1.6"\n}\n'

_PROVIDER_BLOCKS = {
    "aws": 'provider "aws" {\n  region = var.region\n}\n',
    "azure": 'provider "azurerm" {\n  features {}\n}\n',
    "gcp": 'provider "google" {\n  project = var.gcp_project\n  region  = var.region\n}\n',
}

_BACKEND_BLOCKS = {
    "aws": ('terraform {\n  backend "s3" {\n'
            '    bucket = "genesis-tfstate"\n'
            '    key    = "genesis/${var.environment}.tfstate"\n'
            '    region = var.region\n  }\n}\n'),
    "azure": ('terraform {\n  backend "azurerm" {\n'
              '    resource_group_name  = "genesis-tfstate"\n'
              '    storage_account_name = "genesistfstate"\n'
              '    container_name       = "tfstate"\n'
              '    key                  = "genesis-${var.environment}.tfstate"\n'
              '  }\n}\n'),
    "gcp": ('terraform {\n  backend "gcs" {\n'
            '    bucket = "genesis-tfstate"\n'
            '    prefix = "genesis/${var.environment}"\n  }\n}\n'),
}

_DEFAULT_REGION = {"aws": "us-east-1", "azure": "eastus", "gcp": "us-central1"}


def _slug(text: str) -> str:
    import re
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").strip().lower()).strip("-")
    return (slug or "resource")[:64]


def generate(
    provider: str = "aws",
    descriptors: list[dict[str, Any]] | None = None,
    *,
    environment: str = "staging",
    region: str = "",
) -> dict[str, Any]:
    """Render terraform files dict for ``descriptors`` (pure, offline).

    Returns ``{provider, environment, region, files: {path: content},
    resource_count}``. Layout: ``main.tf`` (module calls), ``modules/<svc>/
    main.tf`` per service, ``variables.tf``, ``outputs.tf``, ``backend.tf``,
    ``providers.tf``, ``envs/staging.tfvars``, ``envs/prod.tfvars``.
    """
    pname = str(provider or "aws").lower()
    if pname not in SUPPORTED_PROVIDERS:
        pname = "aws"
    descriptors = list(descriptors or [])
    environment = str(environment or "staging")
    region = str(region or _DEFAULT_REGION[pname])

    by_service: dict[str, list[dict[str, Any]]] = {}
    for desc in descriptors:
        by_service.setdefault(str(desc.get("service") or "misc"), []).append(desc)

    files: dict[str, str] = {}
    # -- modules -----------------------------------------------------------
    module_calls: list[str] = []
    for service in sorted(by_service):
        resources = sorted(by_service[service], key=lambda d: str(d.get("name")))
        body = [f"# module: {service} ({len(resources)} resources)",
                f"# provider: {pname}"]
        for desc in resources:
            name = _slug(desc.get("name"))
            kind = str(desc.get("kind") or "resource")
            body.append(f'resource "{kind}" "{name}" {{')
            body.append(f'  # service = "{service}"')
            cfg = desc.get("config") or {}
            if isinstance(cfg, dict):
                for key in sorted(cfg):
                    body.append(f"  # {key} = {cfg[key]!r}")
            labels = desc.get("labels") or {}
            if isinstance(labels, dict) and labels:
                body.append("  tags = {")
                for key in sorted(labels):
                    body.append(f'    "{key}" = "{labels[key]}"')
                body.append("  }")
            body.append("}")
            body.append("")
        files[f"modules/{_slug(service)}/main.tf"] = "\n".join(body).rstrip() + "\n"
        module_calls.append(f'module "{_slug(service)}" {{\n'
                            f'  source      = "./modules/{_slug(service)}"\n'
                            f'  environment = var.environment\n}}\n')
    files["main.tf"] = (_TERRAFORM_BLOCK + "\n"
                        + "\n".join(module_calls)).rstrip() + "\n"
    # -- variables / outputs / backend / providers --------------------------
    files["variables.tf"] = (
        'variable "environment" {\n  description = "staging or prod"\n'
        '  type        = string\n  default     = "staging"\n}\n\n'
        'variable "region" {\n  description = "cloud region"\n'
        '  type        = string\n'
        f'  default     = "{region}"\n}}\n\n'
        'variable "gcp_project" {\n  description = "GCP project id (gcp only)"\n'
        '  type        = string\n  default     = ""\n}\n'
    )
    outputs = ['output "environment" {\n  value = var.environment\n}\n']
    for service in sorted(by_service):
        outputs.append(f'output "{_slug(service)}_module" {{\n'
                       f'  value = module.{_slug(service)}\n}}\n')
    files["outputs.tf"] = "\n".join(outputs).rstrip() + "\n"
    files["backend.tf"] = _BACKEND_BLOCKS[pname]
    files["providers.tf"] = _TERRAFORM_BLOCK + "\n" + _PROVIDER_BLOCKS[pname]
    files["envs/staging.tfvars"] = f'environment = "staging"\nregion = "{region}"\n'
    files["envs/prod.tfvars"] = f'environment = "prod"\nregion = "{region}"\n'
    return {"provider": pname, "environment": environment, "region": region,
            "files": files, "resource_count": len(descriptors),
            "modules": sorted(f"modules/{_slug(s)}" for s in by_service)}


def validate_hcl(files: dict[str, str]) -> dict[str, Any]:
    """Offline HCL sanity: balanced braces/parens, required blocks.

    Returns ``{ok, errors}``. Never shells out.
    """
    errors: list[str] = []
    files = dict(files or {})
    if not files:
        return {"ok": False, "errors": ["no files generated"]}
    joined = "\n".join(files.values())
    for path, content in sorted(files.items()):
        text = str(content or "")
        if text.count("{") != text.count("}"):
            errors.append(f"{path}: unbalanced braces "
                          f"({text.count('{')} open vs {text.count('}')} close)")
        if text.count("(") != text.count(")"):
            errors.append(f"{path}: unbalanced parens")
        if "```" in text:
            errors.append(f"{path}: markdown fence leaked into HCL")
    if "terraform" not in joined:
        errors.append("missing required block: terraform")
    if "provider" not in joined:
        errors.append("missing required block: provider")
    if "variable" not in joined and "variable \"environment\"" not in joined:
        errors.append("missing required block: variable")
    if "output" not in joined:
        errors.append("missing required block: output")
    if not any(p.startswith("modules/") for p in files):
        errors.append("missing modules/ directory")
    if not any(p.startswith("envs/") for p in files):
        errors.append("missing envs/ tfvars")
    if not any("backend" in str(content) for content in files.values()):
        errors.append("missing backend block")
    return {"ok": not errors, "errors": errors}


def terraform_available() -> dict[str, Any]:
    """Return ``{ok, path}`` for the terraform binary (no execution)."""
    path = shutil.which("terraform")
    if path:
        return {"ok": True, "path": path}
    return {"ok": False, "path": "",
            "reason": "terraform binary not found on PATH"}


def run_terraform(files: dict[str, str],
                  *,
                  timeout_s: int = 60) -> dict[str, Any]:
    """Run ``terraform fmt -check`` + ``validate`` when binary present.

    Writes ``files`` to a temp dir (cleaned up in a finally path) and runs
    ``terraform init -backend=false`` + ``fmt -check`` + ``validate``. When
    the binary is absent returns ``{status: "SKIPPED", reason}`` — never a
    faked pass. ``plan`` is intentionally not executed (needs credentials).
    """
    probe = terraform_available()
    if not probe.get("ok"):
        return {"status": "SKIPPED",
                "reason": str(probe.get("reason") or "terraform not installed"),
                "fmt": "SKIPPED", "validate": "SKIPPED", "plan": "SKIPPED"}
    tmpdir = tempfile.mkdtemp(prefix="genesis-tf-")
    try:
        for rel, content in (files or {}).items():
            dest = Path(tmpdir) / str(rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(str(content or ""), encoding="utf-8")

        def _run(*args: str) -> dict[str, Any]:
            try:
                proc = subprocess.run(
                    ["terraform", *args], cwd=tmpdir, capture_output=True,
                    text=True, timeout=int(timeout_s))
                return {"code": int(proc.returncode),
                        "stdout": (proc.stdout or "")[-2000:],
                        "stderr": (proc.stderr or "")[-2000:]}
            except FileNotFoundError:
                return {"code": -1, "stdout": "",
                        "stderr": "terraform binary disappeared"}
            except subprocess.TimeoutExpired:
                return {"code": -1, "stdout": "", "stderr": "timed out"}

        _run("init", "-backend=false", "-input=false", "-no-color")
        fmt = _run("fmt", "-check", "-no-color")
        validate = _run("validate", "-no-color")
        ok = fmt.get("code") == 0 and validate.get("code") == 0
        return {"status": "OK" if ok else "FAILED",
                "fmt": fmt, "validate": validate, "plan": "SKIPPED",
                "plan_reason": "terraform plan needs cloud credentials; not run offline"}
    finally:
        try:
            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception:
            pass


def policy_validate(descriptors: list[dict[str, Any]] | dict[str, Any]) -> dict[str, Any]:
    """Validate descriptors against PolicyEngine-style rules.

    Rules: no ``0.0.0.0/0`` ingress; storage encrypted; DB private.
    Accepts a descriptor list or a ``build_plan()`` result dict.
    Returns ``{ok, violations}``.
    """
    if isinstance(descriptors, dict):
        plan = descriptors.get("plan") or {}
        items = plan.get("resources") or descriptors.get("resources") or []
    else:
        items = list(descriptors or [])
    violations: list[str] = []
    for desc in items:
        name = str(desc.get("name") or "?")
        cfg = desc.get("config") or {}
        service = str(desc.get("service") or "")
        # 1. open ingress
        for rule in (cfg.get("ingress") or []):
            if isinstance(rule, dict) and str(rule.get("cidr") or "") == "0.0.0.0/0":
                violations.append(f"{name}: open ingress 0.0.0.0/0 forbidden")
        # 2. storage must be encrypted / non-public
        if service in ("s3", "blob", "gcs"):
            encrypted = bool(cfg.get("encrypted") or cfg.get("encryption"))
            pap = cfg.get("public_access_prevention", "enforced")
            public = (cfg.get("public_access_block") is False
                      or cfg.get("public_blob_access") is True
                      or (pap is not None and pap != "enforced"))
            if not encrypted:
                violations.append(f"{name}: storage must be encrypted at rest")
            if public:
                violations.append(f"{name}: storage must block public access")
        # 3. databases must be private
        if service in ("rds", "postgres", "cloudsql"):
            if cfg.get("publicly_accessible") is True or cfg.get("public_ip") is True \
               or cfg.get("public_access") is True:
                violations.append(f"{name}: database must not be publicly accessible")
            if cfg.get("encrypted") is False:
                violations.append(f"{name}: database must be encrypted at rest")
    # Env-level transparency: flag when checks ran against zero resources.
    if not items:
        violations.append("no resources to validate")
    return {"ok": not violations, "violations": violations}


__all__ = [
    "SUPPORTED_PROVIDERS", "generate", "validate_hcl",
    "terraform_available", "run_terraform", "policy_validate",
]
