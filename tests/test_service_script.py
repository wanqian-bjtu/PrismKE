from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "prismke.sh"
pytestmark = pytest.mark.skipif(os.name != "posix", reason="service scripts require POSIX")


def _executable(path: Path, content: str) -> None:
    path.write_text(content.strip() + "\n", encoding="utf-8")
    path.chmod(0o755)


@dataclass
class FakeRuntime:
    project: Path
    state: Path
    env: dict[str, str]

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SCRIPT), *arguments],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )


@pytest.fixture
def fake_runtime(tmp_path: Path) -> FakeRuntime:
    project = tmp_path / "PrismKE"
    state = tmp_path / "state"
    fake_bin = tmp_path / "bin"
    for directory in (
        project / ".venv" / "bin",
        project / "runtime" / "neo4j" / "current" / "bin",
        project / "runtime" / "neo4j" / "current" / "conf",
        project / "runtime" / "neo4j" / "logs",
        project / "runtime" / "logs",
        project / "scripts",
        state,
        fake_bin,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    (project / ".env").write_text("PRISMKE_LLM_API_KEY=sk-private-do-not-print\n", encoding="utf-8")
    (project / "runtime" / "neo4j" / "logs" / "neo4j.log").write_text(
        "neo4j ready\n", encoding="utf-8"
    )
    (project / "runtime" / "neo4j" / "current" / "conf" / "neo4j.conf").write_text(
        "server.default_listen_address=127.0.0.1\n", encoding="utf-8"
    )
    for name in ("service_profile.sh", "start_web.sh", "start_neo4j.sh", "prismke.sh"):
        shutil.copyfile(SCRIPT.parent / name, project / "scripts" / name)

    _executable(
        project / ".venv" / "bin" / "python",
        """
#!/usr/bin/env bash
if [[ "$1" == "-c" ]]; then
  if [[ "$2" == *"api_token"* ]]; then
    printf '%s\\n' "${FAKE_API_TOKEN:-}"
  else
    echo "${FAKE_API_PORT:-18000}"
  fi
  exit 0
fi
if [[ "$1" == "-" && $# -eq 2 ]]; then
  test -f "${FAKE_STATE}/port-$2"
  exit $?
fi
if [[ "$1" == "-" ]]; then
  echo "fake-password"
  exit 0
fi
exit 2
""",
    )
    _executable(
        project / ".venv" / "bin" / "prismke",
        '#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >"${FAKE_STATE}/web-args"',
    )
    _executable(
        project / "runtime" / "neo4j" / "current" / "bin" / "neo4j-admin",
        "#!/usr/bin/env bash\nexit 0",
    )
    _executable(
        project / "runtime" / "neo4j" / "current" / "bin" / "neo4j",
        """
#!/usr/bin/env bash
case "$1" in
  status)
    if [[ -f "${FAKE_STATE}/neo4j-${PRISMKE_NEO4J_BOLT_PORT:-7687}" ]]; then
      echo "Neo4j is running at pid 1111"
      exit 0
    fi
    exit 3
    ;;
  stop)
    rm -f \
      "${FAKE_STATE}/neo4j-${PRISMKE_NEO4J_BOLT_PORT:-7687}" \
      "${FAKE_STATE}/port-${PRISMKE_NEO4J_HTTP_PORT:-7474}" \
      "${FAKE_STATE}/port-${PRISMKE_NEO4J_BOLT_PORT:-7687}"
    echo "Neo4j stopped"
    ;;
  start)
    [[ "${FAKE_NEO4J_FAIL:-0}" != "1" ]] || exit 1
    touch \
      "${FAKE_STATE}/neo4j-${PRISMKE_NEO4J_BOLT_PORT:-7687}" \
      "${FAKE_STATE}/port-${PRISMKE_NEO4J_HTTP_PORT:-7474}" \
      "${FAKE_STATE}/port-${PRISMKE_NEO4J_BOLT_PORT:-7687}"
    echo "Neo4j started"
    ;;
  *) exit 2 ;;
esac
""",
    )
    _executable(
        fake_bin / "tmux",
        """
#!/usr/bin/env bash
command="$1"
shift
session=""
previous=""
for argument in "$@"; do
  if [[ "${previous}" == "-t" || "${previous}" == "-s" ]]; then
    session="${argument}"
    break
  fi
  previous="${argument}"
done
case "${command}" in
  has-session) test -f "${FAKE_STATE}/session-${session}" ;;
  new-session)
    [[ "${FAKE_TMUX_FAIL:-0}" != "1" ]] || exit 1
    touch "${FAKE_STATE}/session-${session}" "${FAKE_STATE}/port-${FAKE_API_PORT:-18000}"
    printf '%s\n' "$*" >"${FAKE_STATE}/command-${session}"
    echo "new-session:${session}" >>"${FAKE_STATE}/events"
    ;;
  send-keys|kill-session)
    rm -f "${FAKE_STATE}/session-${session}" "${FAKE_STATE}/port-${FAKE_API_PORT:-18000}"
    echo "stop-session:${session}" >>"${FAKE_STATE}/events"
    ;;
  list-panes) echo 2222 ;;
  *) exit 2 ;;
esac
""",
    )
    _executable(
        fake_bin / "curl",
        """
#!/usr/bin/env bash
if [[ "$*" == *"Authorization: Bearer"* ]]; then
  touch "${FAKE_STATE}/health-auth-present"
fi
if [[ -n "${FAKE_EXPECTED_TOKEN:-}" ]] \\
  && [[ "$*" != *"Authorization: Bearer ${FAKE_EXPECTED_TOKEN}"* ]]; then
  exit 22
fi
if [[ "${FAKE_HEALTH:-ok}" == "degraded" ]]; then
  echo '{"status":"degraded","graph":{"healthy":false}}'
  exit 0
fi
if [[ -f "${FAKE_STATE}/neo4j-${PRISMKE_NEO4J_BOLT_PORT:-7687}" ]] \
  && [[ -f "${FAKE_STATE}/session-${PRISMKE_TMUX_SESSION:-prismke-web}" ]]; then
  echo '{"status":"ok","graph":{"backend":"neo4j","healthy":true}}'
  exit 0
fi
exit 7
""",
    )
    _executable(
        fake_bin / "tail",
        """
#!/usr/bin/env bash
for argument in "$@"; do
  if [[ "${argument}" == "-F" ]]; then
    echo "tail-follow" >>"${FAKE_STATE}/events"
    exit 0
  fi
done
exec /usr/bin/tail "$@"
""",
    )

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env['PATH']}",
            "FAKE_STATE": str(state),
            "FAKE_API_PORT": "18000",
            "PRISMKE_PROJECT_DIR": str(project),
            "PRISMKE_RUNTIME_DIR": str(project / "runtime"),
            "PRISMKE_START_TIMEOUT": "1",
        }
    )
    return FakeRuntime(project=project, state=state, env=env)


def test_help_and_unknown_command(fake_runtime: FakeRuntime) -> None:
    help_result = fake_runtime.run("--help")
    unknown_result = fake_runtime.run("unknown")
    assert help_result.returncode == 0
    assert "prismke.sh start" in help_result.stdout
    assert unknown_result.returncode == 2
    assert "Usage:" in unknown_result.stderr


@pytest.mark.parametrize("mode", ["disabled", "valid", "invalid"])
def test_health_authentication_and_token_redaction(fake_runtime: FakeRuntime, mode: str) -> None:
    token = "test-health-token" if mode != "disabled" else ""
    fake_runtime.env.update({"FAKE_API_TOKEN": token, "FAKE_EXPECTED_TOKEN": token})
    assert fake_runtime.run("start").returncode == 0
    if mode == "invalid":
        fake_runtime.env["FAKE_EXPECTED_TOKEN"] = "different-test-token"
    result = fake_runtime.run("health")
    assert (result.returncode == 0) is (mode != "invalid")
    assert (fake_runtime.state / "health-auth-present").exists() is bool(token)
    assert "test-health-token" not in result.stdout + result.stderr


def test_project_is_discovered_from_script_path(fake_runtime: FakeRuntime) -> None:
    env = fake_runtime.env.copy()
    env.pop("PRISMKE_PROJECT_DIR")
    env.pop("PRISMKE_RUNTIME_DIR")
    result = subprocess.run(
        ["bash", str(fake_runtime.project / "scripts" / "prismke.sh"), "start"],
        cwd=fake_runtime.state,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 0
    assert (
        fake_runtime.project / "runtime" / "services" / "v012" / "neo4j" / "conf" / "neo4j.conf"
    ).exists()
    assert "sk-private-do-not-print" not in result.stdout + result.stderr


def test_web_entrypoint_is_foreground_and_loopback_only(fake_runtime: FakeRuntime) -> None:
    env = fake_runtime.env.copy()
    env["PRISMKE_NEO4J_CONF"] = str(fake_runtime.project / "runtime" / "neo4j" / "current" / "conf")
    result = subprocess.run(
        ["bash", str(fake_runtime.project / "scripts" / "start_web.sh")],
        cwd=fake_runtime.state,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert (fake_runtime.state / "web-args").read_text() == "serve --host 127.0.0.1 --port 8000\n"
    env["PRISMKE_API_HOST"] = "0.0.0.0"
    rejected = subprocess.run(
        ["bash", str(fake_runtime.project / "scripts" / "start_web.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rejected.returncode == 1
    assert "127.0.0.1" in rejected.stderr
    assert "sk-private-do-not-print" not in rejected.stderr


def test_neo4j_entrypoint_prepares_only_the_isolated_instance(
    fake_runtime: FakeRuntime,
) -> None:
    env = fake_runtime.env.copy()
    env.pop("PRISMKE_RUNTIME_DIR")
    result = subprocess.run(
        ["bash", str(fake_runtime.project / "scripts" / "start_neo4j.sh"), "--prepare"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    config = (
        fake_runtime.project / "runtime" / "services" / "v012" / "neo4j" / "conf" / "neo4j.conf"
    )
    assert result.returncode == 0
    assert f"server.directories.data={config.parent.parent / 'data'}" in config.read_text()
    assert f"server.directories.run={config.parent.parent / 'run'}" in config.read_text()
    assert not (fake_runtime.state / "neo4j-7687").exists()
    config.write_text(config.read_text().replace("/services/v012/", "/neo4j/"))
    rejected = subprocess.run(
        ["bash", str(fake_runtime.project / "scripts" / "start_neo4j.sh"), "--prepare"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rejected.returncode == 1
    assert "selected runtime directory" in rejected.stderr


def test_custom_runtime_prepares_its_own_configuration(fake_runtime: FakeRuntime) -> None:
    env = fake_runtime.env.copy()
    runtime = fake_runtime.project / "runtime" / "another-instance"
    env["PRISMKE_RUNTIME_DIR"] = str(runtime)
    result = subprocess.run(
        ["bash", str(fake_runtime.project / "scripts" / "start_neo4j.sh"), "--prepare"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    config = (runtime / "neo4j" / "conf" / "neo4j.conf").read_text()
    assert f"server.directories.data={runtime / 'neo4j' / 'data'}" in config
    assert f"server.directories.run={runtime / 'neo4j' / 'run'}" in config


def test_primary_scripts_have_no_machine_specific_path() -> None:
    for name in (
        "prismke.sh",
        "service_profile.sh",
        "start_web.sh",
        "start_neo4j.sh",
        "install_neo4j.sh",
        "install_mineru.sh",
        "start_mineru.sh",
        "status_mineru.sh",
        "stop_mineru.sh",
    ):
        assert "/root/autodl-tmp" not in (SCRIPT.parent / name).read_text()


def test_mineru_scripts_are_valid_and_loopback_only() -> None:
    for name in (
        "install_mineru.sh",
        "start_mineru.sh",
        "status_mineru.sh",
        "stop_mineru.sh",
    ):
        result = subprocess.run(
            ["bash", "-n", str(SCRIPT.parent / name)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
    start = (SCRIPT.parent / "start_mineru.sh").read_text()
    assert "--host 127.0.0.1" in start
    assert "--concurrency 1" in start
    assert "0.0.0.0" not in start


def test_full_lifecycle_is_idempotent_and_redacts_environment(
    fake_runtime: FakeRuntime,
) -> None:
    first = fake_runtime.run("start")
    second = fake_runtime.run("start")
    status = fake_runtime.run("status")
    health = fake_runtime.run("health")

    assert first.returncode == second.returncode == status.returncode == health.returncode == 0
    assert "already healthy" in second.stdout
    assert "sk-private-do-not-print" not in first.stdout + first.stderr + status.stdout
    events = (fake_runtime.state / "events").read_text(encoding="utf-8")
    assert events.count("new-session:prismke-web") == 1

    web_log = fake_runtime.project / "runtime" / "logs" / "prismke-web.log"
    web_log.write_text("line one\nline two\n", encoding="utf-8")
    logs = fake_runtime.run("logs", "web", "--lines", "1")
    follow = fake_runtime.run("logs", "web", "--lines", "1", "--follow")
    assert logs.returncode == follow.returncode == 0
    assert logs.stdout == "line two\n"
    assert "tail-follow" in (fake_runtime.state / "events").read_text(encoding="utf-8")

    stopped = fake_runtime.run("stop")
    stopped_again = fake_runtime.run("stop")
    final_status = fake_runtime.run("status")
    assert stopped.returncode == stopped_again.returncode == 0
    assert "already stopped" in stopped_again.stdout
    assert final_status.returncode == 1


def test_port_conflict_is_detected_before_starting_neo4j(
    fake_runtime: FakeRuntime,
) -> None:
    (fake_runtime.state / "port-18000").touch()
    result = fake_runtime.run("start")
    assert result.returncode == 1
    assert "Port 18000 is already in use" in result.stderr
    assert not (fake_runtime.state / "neo4j-7687").exists()


@pytest.mark.parametrize("failure", ["health", "tmux"])
def test_failed_web_start_rolls_back_new_neo4j(fake_runtime: FakeRuntime, failure: str) -> None:
    if failure == "health":
        fake_runtime.env["FAKE_HEALTH"] = "degraded"
    else:
        fake_runtime.env["FAKE_TMUX_FAIL"] = "1"
    result = fake_runtime.run("start")
    assert result.returncode == 1
    assert not (fake_runtime.state / "neo4j-7687").exists()
    assert not (fake_runtime.state / "session-prismke-web").exists()


def test_web_log_rotates_and_logs_validate_arguments(fake_runtime: FakeRuntime) -> None:
    web_log = fake_runtime.project / "runtime" / "logs" / "prismke-web.log"
    with web_log.open("wb") as stream:
        stream.seek(10 * 1024 * 1024)
        stream.write(b"x")
    result = fake_runtime.run("start")
    invalid = fake_runtime.run("logs", "web", "--lines", "0")
    assert result.returncode == 0
    assert web_log.with_suffix(".log.1").exists()
    assert invalid.returncode == 1
    assert "positive integer" in invalid.stderr


def test_two_instances_have_isolated_ports_locks_logs_and_processes(
    fake_runtime: FakeRuntime,
) -> None:
    first = fake_runtime
    second_runtime = fake_runtime.project / "runtime-canary"
    second_conf = second_runtime / "neo4j" / "conf"
    second_conf.mkdir(parents=True)
    second_env = first.env.copy()
    second_env.update(
        {
            "FAKE_API_PORT": "18001",
            "PRISMKE_RUNTIME_DIR": str(second_runtime),
            "PRISMKE_NEO4J_HOME": str(fake_runtime.project / "runtime" / "neo4j" / "current"),
            "PRISMKE_NEO4J_CONF": str(second_conf),
            "PRISMKE_NEO4J_HTTP_PORT": "17474",
            "PRISMKE_NEO4J_BOLT_PORT": "17687",
            "PRISMKE_NEO4J_URI": "bolt://127.0.0.1:17687",
            "PRISMKE_API_PORT": "18001",
            "PRISMKE_TMUX_SESSION": "prismke-v091-canary",
            "PRISMKE_HEALTH_URL": "http://127.0.0.1:18001/api/v1/health",
        }
    )
    second = FakeRuntime(project=first.project, state=first.state, env=second_env)

    assert first.run("start").returncode == 0
    assert second.run("start").returncode == 0
    assert (first.state / "neo4j-7687").exists()
    assert (first.state / "neo4j-17687").exists()
    assert (first.state / "session-prismke-web").exists()
    assert (first.state / "session-prismke-v091-canary").exists()
    canary_command = (first.state / "command-prismke-v091-canary").read_text(encoding="utf-8")
    assert "PRISMKE_API_PORT=18001" in canary_command
    assert "PRISMKE_NEO4J_URI=bolt://127.0.0.1:17687" in canary_command
    assert "sk-private-do-not-print" not in canary_command
    assert (first.project / "runtime" / "prismke-service.lock").exists()
    assert (second_runtime / "prismke-service.lock").exists()

    default_log = first.project / "runtime" / "logs" / "prismke-web.log"
    canary_log = second_runtime / "logs" / "prismke-web.log"
    default_log.write_text("default\n", encoding="utf-8")
    canary_log.write_text("canary\n", encoding="utf-8")
    assert first.run("logs", "web").stdout == "default\n"
    assert second.run("logs", "web").stdout == "canary\n"

    assert second.run("stop").returncode == 0
    assert first.run("status").returncode == 0
    assert not (first.state / "neo4j-17687").exists()
    assert not (first.state / "session-prismke-v091-canary").exists()
    assert (first.state / "neo4j-7687").exists()
    assert (first.state / "session-prismke-web").exists()


def test_custom_instance_reports_its_neo4j_port_conflict(
    fake_runtime: FakeRuntime,
) -> None:
    runtime_dir = fake_runtime.project / "runtime-canary"
    conf_dir = runtime_dir / "neo4j" / "conf"
    conf_dir.mkdir(parents=True)
    fake_runtime.env.update(
        {
            "PRISMKE_RUNTIME_DIR": str(runtime_dir),
            "PRISMKE_NEO4J_HOME": str(fake_runtime.project / "runtime" / "neo4j" / "current"),
            "PRISMKE_NEO4J_CONF": str(conf_dir),
            "PRISMKE_NEO4J_HTTP_PORT": "17474",
            "PRISMKE_NEO4J_BOLT_PORT": "17687",
            "PRISMKE_TMUX_SESSION": "prismke-v091-canary",
        }
    )
    (fake_runtime.state / "port-17474").touch()

    result = fake_runtime.run("start")

    assert result.returncode == 1
    assert "Port 17474 is already in use" in result.stderr
    assert "sk-private-do-not-print" not in result.stdout + result.stderr
