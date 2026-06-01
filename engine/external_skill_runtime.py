"""
外部通用 Skill 运行时支持。

把已配置的外部 Skill 同步到当前会话工作空间的 .skills 目录，并提供一个
不经过沙箱的脚本执行入口。执行入口只允许运行对应 Skill 目录内的脚本文件。
"""
import asyncio
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional
from zipfile import ZipFile, BadZipFile


RUN_EXTERNAL_SKILL_SCRIPT_TOOL = "run_external_skill_script"


def _safe_dir_name(value: str) -> str:
    name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", value or "").strip("._-")
    return name[:80] or "external_skill"


def _safe_member_path(name: str) -> Optional[PurePosixPath]:
    normalized = (name or "").replace("\\", "/").strip("/")
    if not normalized or normalized.endswith("/"):
        return None
    path = PurePosixPath(normalized)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"ZIP 中包含非法路径: {name}")
    return path


def _flatten_single_root(base_dir: Path) -> None:
    children = [p for p in base_dir.iterdir()]
    if len(children) != 1 or not children[0].is_dir():
        return
    nested = children[0]
    tmp = base_dir / "__skill_tmp__"
    nested.rename(tmp)
    for child in tmp.iterdir():
        child.rename(base_dir / child.name)
    tmp.rmdir()


class ExternalSkillRuntime:
    """同步和执行外部通用 Skills。"""

    def __init__(self, workspace_dir: Path):
        self.workspace_dir = Path(workspace_dir).resolve()
        self.skills_dir = self.workspace_dir / ".skills"
        self.manifest_path = self.skills_dir / "_manifest.json"

    async def sync(self, agent: Any, tool_client: Any, user_id: str) -> List[Dict[str, Any]]:
        """同步当前 agent 配置的外部 Skills，并清理已经取消选择的 Skill。"""
        configured = [
            item for item in getattr(agent.tool_config, "external_skills", []) or []
            if getattr(item, "enabled", True)
        ]
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        existing_manifest = self._read_manifest()
        active_skill_ids = {item.skill_id for item in configured}

        for skill_id, meta in existing_manifest.get("skills", {}).items():
            if skill_id not in active_skill_ids:
                target = (self.skills_dir / meta.get("dir_name", "")).resolve()
                if self._is_inside(target, self.skills_dir) and target.exists():
                    shutil.rmtree(target)

        synced = []
        new_manifest = {"skills": {}}
        for item in configured:
            try:
                detail = await tool_client.get_external_skill(item.skill_id, user_id)
                dir_name = self._unique_dir_name(
                    _safe_dir_name(detail.get("name") or item.skill_name or item.skill_id),
                    item.skill_id,
                    new_manifest,
                )
                target = (self.skills_dir / dir_name).resolve()
                if not self._is_inside(target, self.skills_dir):
                    raise ValueError("非法 Skill 目标目录")

                zip_bytes = await tool_client.export_external_skill_zip(item.skill_id, user_id)
                self._extract_zip(zip_bytes, target)
                skill_md = (target / "SKILL.md").read_text(encoding="utf-8", errors="ignore") if (target / "SKILL.md").exists() else ""
                files = self._list_files(target)
                record = {
                    "skill_id": item.skill_id,
                    "name": detail.get("name") or item.skill_name,
                    "display_name": detail.get("display_name") or item.skill_name,
                    "version": detail.get("version") or item.version,
                    "description": detail.get("description") or getattr(item, "description", None),
                    "dir_name": dir_name,
                    "path": str(target),
                    "relative_path": f".skills/{dir_name}",
                    "skill_md": skill_md,
                    "files": files,
                }
                synced.append(record)
                new_manifest["skills"][item.skill_id] = {
                    "dir_name": dir_name,
                    "version": record["version"],
                    "display_name": record["display_name"],
                }
            except Exception as exc:
                synced.append({
                    "skill_id": item.skill_id,
                    "display_name": item.skill_name,
                    "version": item.version,
                    "error": str(exc),
                })

        self.manifest_path.write_text(json.dumps(new_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return synced

    async def sync_local(self, agent: Any) -> List[Dict[str, Any]]:
        """从本地目录同步外部通用 Skills，不依赖 Tool Service。"""
        return await asyncio.to_thread(self._sync_local_sync, agent)

    def _sync_local_sync(self, agent: Any) -> List[Dict[str, Any]]:
        from config import settings

        source_root = Path(settings.external_skills_dir)
        if not source_root.is_absolute():
            source_root = Path.cwd() / source_root
        source_root = source_root.resolve()

        self.skills_dir.mkdir(parents=True, exist_ok=True)
        configured = [
            item for item in getattr(agent.tool_config, "external_skills", []) or []
            if getattr(item, "enabled", True)
        ]

        candidates = []
        if configured:
            for item in configured:
                source = Path(item.skill_id)
                if not source.is_absolute():
                    source = source_root / (item.skill_id or item.skill_name)
                candidates.append({
                    "skill_id": item.skill_id,
                    "display_name": item.skill_name,
                    "version": item.version,
                    "description": item.description,
                    "source": source.resolve(),
                })
        elif source_root.exists():
            for child in sorted(source_root.iterdir()):
                if child.is_dir() and (child / "SKILL.md").exists():
                    candidates.append({
                        "skill_id": child.name,
                        "display_name": child.name,
                        "version": None,
                        "description": None,
                        "source": child.resolve(),
                    })

        new_manifest = {"skills": {}}
        synced = []
        for item in candidates:
            try:
                source = item["source"]
                if not source.exists() or not source.is_dir():
                    raise FileNotFoundError(f"本地 Skill 目录不存在: {source}")
                if not self._is_inside(source, source_root) and source_root.exists():
                    raise ValueError(f"Skill 目录必须位于 EXTERNAL_SKILLS_DIR 内: {source}")

                dir_name = self._unique_dir_name(
                    _safe_dir_name(item["display_name"] or item["skill_id"] or source.name),
                    item["skill_id"] or source.name,
                    new_manifest,
                )
                target = (self.skills_dir / dir_name).resolve()
                if not self._is_inside(target, self.skills_dir):
                    raise ValueError("非法 Skill 目标目录")

                if target.exists():
                    shutil.rmtree(target)
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", ".git", ".venv", "node_modules"))

                skill_md_path = target / "SKILL.md"
                skill_md = skill_md_path.read_text(encoding="utf-8", errors="ignore") if skill_md_path.exists() else ""
                files = self._list_files(target)
                record = {
                    "skill_id": item["skill_id"] or source.name,
                    "name": item["display_name"] or source.name,
                    "display_name": item["display_name"] or source.name,
                    "version": item["version"] or "local",
                    "description": item["description"],
                    "dir_name": dir_name,
                    "path": str(target),
                    "relative_path": f".skills/{dir_name}",
                    "skill_md": skill_md,
                    "files": files,
                }
                synced.append(record)
                new_manifest["skills"][record["skill_id"]] = {
                    "dir_name": dir_name,
                    "version": record["version"],
                    "display_name": record["display_name"],
                }
            except Exception as exc:
                synced.append({
                    "skill_id": item.get("skill_id"),
                    "display_name": item.get("display_name"),
                    "version": item.get("version"),
                    "error": str(exc),
                })

        self.manifest_path.write_text(json.dumps(new_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return synced

    def get_tool_definition(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": RUN_EXTERNAL_SKILL_SCRIPT_TOOL,
                "description": "运行已加载外部 Skill 目录中的脚本文件。脚本必须位于当前会话 workspace/.skills 下，执行不会经过沙箱。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "skill_name": {
                            "type": "string",
                            "description": "外部 Skill 名称、展示名称或目录名"
                        },
                        "script_path": {
                            "type": "string",
                            "description": "相对于该 Skill 目录的脚本路径，例如 scripts/main.py"
                        },
                        "args": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "命令行参数列表"
                        },
                        "stdin": {
                            "type": "string",
                            "description": "可选标准输入内容"
                        },
                        "timeout_seconds": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 120,
                            "description": "执行超时时间，默认 30 秒"
                        }
                    },
                    "required": ["skill_name", "script_path"]
                }
            }
        }

    async def execute_script(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return await asyncio.to_thread(self._execute_script_sync, arguments or {})

    def _execute_script_sync(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        skill_name = str(arguments.get("skill_name") or "").strip()
        script_path = str(arguments.get("script_path") or "").strip()
        args = arguments.get("args") or []
        stdin = arguments.get("stdin")
        timeout = int(arguments.get("timeout_seconds") or 30)
        timeout = max(1, min(timeout, 120))
        if not skill_name or not script_path:
            raise ValueError("skill_name 和 script_path 不能为空")
        if not isinstance(args, list):
            raise ValueError("args 必须是字符串数组")

        skill_dir = self._resolve_skill_dir(skill_name)
        rel = _safe_member_path(script_path)
        if rel is None:
            raise ValueError("script_path 非法")
        script = (skill_dir / rel.as_posix()).resolve()
        if not self._is_inside(script, skill_dir) or not script.exists() or not script.is_file():
            raise FileNotFoundError(f"脚本不存在: {script_path}")

        command = self._build_command(script, [str(item) for item in args])
        env = os.environ.copy()
        env.update({
            "SKILL_DIR": str(skill_dir),
            "WORKSPACE_DIR": str(self.workspace_dir),
        })
        completed = subprocess.run(
            command,
            cwd=str(self.workspace_dir),
            input=stdin,
            text=True,
            capture_output=True,
            timeout=timeout,
            env=env,
            shell=False,
        )
        return {
            "success": completed.returncode == 0,
            "returncode": completed.returncode,
            "command": command,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "skill_path": str(skill_dir),
            "script_path": str(script),
        }

    def _build_command(self, script: Path, args: List[str]) -> List[str]:
        suffix = script.suffix.lower()
        if suffix == ".py":
            return [sys.executable, str(script), *args]
        if suffix in (".js", ".mjs", ".cjs"):
            return ["node", str(script), *args]
        if suffix in (".sh", ".bash"):
            return ["bash", str(script), *args]
        return [str(script), *args]

    def _resolve_skill_dir(self, skill_name: str) -> Path:
        manifest = self._read_manifest()
        normalized = skill_name.lower()
        for meta in manifest.get("skills", {}).values():
            candidates = [
                str(meta.get("dir_name") or ""),
                str(meta.get("display_name") or ""),
            ]
            if any(candidate.lower() == normalized for candidate in candidates):
                target = (self.skills_dir / meta.get("dir_name", "")).resolve()
                if self._is_inside(target, self.skills_dir) and target.exists():
                    return target
        direct = (self.skills_dir / _safe_dir_name(skill_name)).resolve()
        if self._is_inside(direct, self.skills_dir) and direct.exists():
            return direct
        raise FileNotFoundError(f"未找到外部 Skill: {skill_name}")

    def _extract_zip(self, zip_bytes: bytes, target: Path) -> None:
        if target.exists():
            shutil.rmtree(target)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            try:
                with ZipFile(io.BytesIO(zip_bytes)) as zf:
                    for info in zf.infolist():
                        rel = _safe_member_path(info.filename)
                        if rel is None:
                            continue
                        dest = (tmp_dir / rel.as_posix()).resolve()
                        if not self._is_inside(dest, tmp_dir):
                            raise ValueError(f"ZIP 中包含非法路径: {info.filename}")
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(info) as src, dest.open("wb") as out:
                            shutil.copyfileobj(src, out)
            except BadZipFile as exc:
                raise ValueError("外部 Skill ZIP 无法解析") from exc
            _flatten_single_root(tmp_dir)
            shutil.copytree(tmp_dir, target)

    def _list_files(self, base_dir: Path) -> List[Dict[str, Any]]:
        files = []
        for path in sorted(base_dir.rglob("*")):
            if path.is_file():
                rel = path.relative_to(base_dir).as_posix()
                files.append({"path": rel, "size": path.stat().st_size})
        return files

    def _read_manifest(self) -> Dict[str, Any]:
        if not self.manifest_path.exists():
            return {"skills": {}}
        try:
            return json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return {"skills": {}}

    def _unique_dir_name(self, base_name: str, skill_id: str, manifest: Dict[str, Any]) -> str:
        used = {item.get("dir_name") for item in manifest.get("skills", {}).values()}
        candidate = base_name
        if candidate not in used:
            return candidate
        suffix = skill_id[:8]
        return f"{base_name}_{suffix}"

    @staticmethod
    def _is_inside(path: Path, parent: Path) -> bool:
        try:
            path.resolve().relative_to(parent.resolve())
            return True
        except ValueError:
            return False
