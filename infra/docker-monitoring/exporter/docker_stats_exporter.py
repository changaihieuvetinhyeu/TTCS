#!/usr/bin/env python3
import http.client
import json
import os
import socket
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


SOCKET_PATH = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
FILTER_COMPOSE_PROJECT = os.environ.get("FILTER_COMPOSE_PROJECT", "infra")
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "9105"))


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str):
        super().__init__("localhost")
        self.socket_path = socket_path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(10)
        self.sock.connect(self.socket_path)


class DockerClient:
    def __init__(self, socket_path: str):
        self.socket_path = socket_path

    def get_json(self, path: str):
        conn = UnixHTTPConnection(self.socket_path)
        conn.request("GET", path)
        response = conn.getresponse()
        payload = response.read()
        conn.close()
        if response.status != 200:
            raise RuntimeError(f"Docker API {path} returned {response.status}: {payload[:200]!r}")
        return json.loads(payload.decode("utf-8"))


def escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\"", "\\\"")


def format_labels(labels: dict) -> str:
    return ",".join(f'{key}="{escape_label(str(value))}"' for key, value in labels.items())


def get_container_labels(container: dict) -> dict:
    labels = container.get("Labels") or {}
    name = (container.get("Names") or [""])[0].lstrip("/")
    compose_project = labels.get("com.docker.compose.project", "")
    compose_service = labels.get("com.docker.compose.service", "")
    return {
        "container_id": container.get("Id", ""),
        "container_name": name,
        "compose_project": compose_project,
        "compose_service": compose_service,
        "image": container.get("Image", ""),
        "state": container.get("State", ""),
        "status": container.get("Status", ""),
    }


def should_include(container: dict) -> bool:
    labels = container.get("Labels") or {}
    compose_project = labels.get("com.docker.compose.project", "")
    if FILTER_COMPOSE_PROJECT:
        return compose_project == FILTER_COMPOSE_PROJECT
    name = (container.get("Names") or [""])[0].lstrip("/")
    return name.startswith("clinic-") and not name.startswith("clinic-monitor-")


def sum_network_bytes(networks: dict, field: str) -> int:
    total = 0
    for stats in (networks or {}).values():
        total += int(stats.get(field, 0) or 0)
    return total


def sum_block_io(blkio_stats: dict, op_name: str) -> int:
    total = 0
    for item in blkio_stats.get("io_service_bytes_recursive") or []:
        if str(item.get("op", "")).lower() == op_name.lower():
            total += int(item.get("value", 0) or 0)
    return total


def compute_cpu_percent(stats: dict) -> float:
    cpu_stats = stats.get("cpu_stats") or {}
    precpu_stats = stats.get("precpu_stats") or {}
    cpu_delta = (
        int(((cpu_stats.get("cpu_usage") or {}).get("total_usage")) or 0)
        - int(((precpu_stats.get("cpu_usage") or {}).get("total_usage")) or 0)
    )
    system_delta = int(cpu_stats.get("system_cpu_usage") or 0) - int(
        precpu_stats.get("system_cpu_usage") or 0
    )
    online_cpus = int(cpu_stats.get("online_cpus") or 0)
    if online_cpus <= 0:
        online_cpus = len(((cpu_stats.get("cpu_usage") or {}).get("percpu_usage")) or []) or 1
    if cpu_delta <= 0 or system_delta <= 0:
        return 0.0
    return (cpu_delta / system_delta) * online_cpus * 100.0


def collect_container_metric_lines(container: dict) -> list[str]:
    client = DockerClient(SOCKET_PATH)
    metric_labels = get_container_labels(container)
    label_string = format_labels(metric_labels)
    stats = client.get_json(f"/containers/{container['Id']}/stats?stream=0")

    memory_stats = stats.get("memory_stats") or {}
    memory_usage = float(memory_stats.get("usage") or 0.0)
    memory_limit = float(memory_stats.get("limit") or 0.0)
    memory_details = memory_stats.get("stats") or {}
    cache_value = float(memory_details.get("inactive_file") or memory_details.get("cache") or 0.0)
    working_set = max(memory_usage - cache_value, 0.0)
    memory_percent = (working_set / memory_limit * 100.0) if memory_limit > 0 else 0.0

    cpu_percent = compute_cpu_percent(stats)
    network_rx = sum_network_bytes(stats.get("networks") or {}, "rx_bytes")
    network_tx = sum_network_bytes(stats.get("networks") or {}, "tx_bytes")
    block_read = sum_block_io(stats.get("blkio_stats") or {}, "Read")
    block_write = sum_block_io(stats.get("blkio_stats") or {}, "Write")
    pid_count = int((stats.get("pids_stats") or {}).get("current") or 0)

    return [
        f"clinic_docker_container_up{{{label_string}}} 1",
        f"clinic_docker_container_info{{{label_string}}} 1",
        f"clinic_docker_container_cpu_percent{{{label_string}}} {cpu_percent}",
        f"clinic_docker_container_memory_usage_bytes{{{label_string}}} {memory_usage}",
        f"clinic_docker_container_memory_working_set_bytes{{{label_string}}} {working_set}",
        f"clinic_docker_container_memory_limit_bytes{{{label_string}}} {memory_limit}",
        f"clinic_docker_container_memory_percent{{{label_string}}} {memory_percent}",
        f"clinic_docker_container_network_rx_bytes{{{label_string}}} {network_rx}",
        f"clinic_docker_container_network_tx_bytes{{{label_string}}} {network_tx}",
        f"clinic_docker_container_block_read_bytes{{{label_string}}} {block_read}",
        f"clinic_docker_container_block_write_bytes{{{label_string}}} {block_write}",
        f"clinic_docker_container_pids{{{label_string}}} {pid_count}",
    ]


def collect_metrics() -> str:
    client = DockerClient(SOCKET_PATH)
    containers = client.get_json("/containers/json?all=0")
    selected = [container for container in containers if should_include(container)]

    lines = [
        "# HELP clinic_docker_container_up Running clinic compose containers discovered by the exporter",
        "# TYPE clinic_docker_container_up gauge",
        "# HELP clinic_docker_container_info Static metadata about clinic compose containers",
        "# TYPE clinic_docker_container_info gauge",
        "# HELP clinic_docker_container_cpu_percent CPU usage percent reported by Docker",
        "# TYPE clinic_docker_container_cpu_percent gauge",
        "# HELP clinic_docker_container_memory_usage_bytes Raw memory usage reported by Docker",
        "# TYPE clinic_docker_container_memory_usage_bytes gauge",
        "# HELP clinic_docker_container_memory_working_set_bytes Memory usage minus cache or inactive file",
        "# TYPE clinic_docker_container_memory_working_set_bytes gauge",
        "# HELP clinic_docker_container_memory_limit_bytes Memory limit reported by Docker",
        "# TYPE clinic_docker_container_memory_limit_bytes gauge",
        "# HELP clinic_docker_container_memory_percent Memory working set percent of limit",
        "# TYPE clinic_docker_container_memory_percent gauge",
        "# HELP clinic_docker_container_network_rx_bytes Network receive bytes since container start",
        "# TYPE clinic_docker_container_network_rx_bytes counter",
        "# HELP clinic_docker_container_network_tx_bytes Network transmit bytes since container start",
        "# TYPE clinic_docker_container_network_tx_bytes counter",
        "# HELP clinic_docker_container_block_read_bytes Block read bytes since container start",
        "# TYPE clinic_docker_container_block_read_bytes counter",
        "# HELP clinic_docker_container_block_write_bytes Block write bytes since container start",
        "# TYPE clinic_docker_container_block_write_bytes counter",
        "# HELP clinic_docker_container_pids Current PID count reported by Docker",
        "# TYPE clinic_docker_container_pids gauge",
    ]

    max_workers = min(len(selected), 8) or 1
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for container_lines in executor.map(collect_container_metric_lines, selected):
            lines.extend(container_lines)

    return "\n".join(lines) + "\n"


class MetricsHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in ("/", "/metrics"):
            self.send_response(404)
            self.end_headers()
            return

        try:
            payload = collect_metrics().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except Exception as exc:
            payload = f"clinic_docker_exporter_scrape_error 1\nclinic_docker_exporter_last_error{{message=\"{escape_label(str(exc))}\"}} 1\n".encode(
                "utf-8"
            )
            self.send_response(500)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    def log_message(self, format: str, *args) -> None:
        return


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), MetricsHandler)
    server.serve_forever()
