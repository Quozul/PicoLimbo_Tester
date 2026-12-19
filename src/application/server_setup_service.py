"""Server setup domain service.

Orchestrates proxy, config, and PicoLimbo subprocess lifecycle
using ProxyFactory and ConfigWriter.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..proxy.base import ProxyManager

from ..config import (
    BUILTIN_VISUAL_FIXTURE,
    BUILTIN_VISUAL_SPAWN_POSITION,
    BUILTIN_VISUAL_SPAWN_ROTATION,
    PICO_LIMBO_INTERNAL_PORT,
    SCHEMATICS_DIR,
    SERVER_ADDRESS,
)
from ..domain.job import Job
from ..domain.value_objects import ProxyType
from ..infrastructure.config_writer import (
    ConfigWriter,
    ServerEntry,
    build_server_config,
)
from ..infrastructure.connection_monitor import ProcessLogMonitor
from ..infrastructure.log_stream import ProcessLogReader
from ..proxy.factory import ProxyFactory
from .server_context import ServerContext

logger = logging.getLogger(__name__)

__all__ = ["ServerSetupService"]

# PicoLimbo config file name (written into the per-job stage directory)
SERVER_CONFIG_FILENAME = "server.toml"


class ServerSetupService:
    """Domain service for setting up proxy, config, and PicoLimbo subprocess.

    Uses ProxyFactory and ConfigWriter.

    Parameters
    ----------
    proxy_factory : ProxyFactory
        Factory for creating proxy manager instances.
    config_writer : ConfigWriter
        Writer for configuration files.
    """

    def __init__(
        self,
        proxy_factory: ProxyFactory,
        config_writer: ConfigWriter,
    ) -> None:
        self._proxy_factory = proxy_factory
        self._config = config_writer

    def setup(
        self,
        job: Job,
        builds_dir: Path,
        proxy_dir: Path,
        plugins_dir: Path,
        webui_dir: Path,
        *,
        game_directory: Path | None = None,
        use_builtin_visual_fixture: bool = False,
    ) -> ServerContext:
        """Set up proxy, config, and PicoLimbo subprocess.

        Parameters
        ----------
        job : Job
            The job being executed.
        builds_dir : Path
            Directory containing build artifacts.
        proxy_dir : Path
            Directory for proxy configuration and jar.
        plugins_dir : Path
            Directory for plugins.
        webui_dir : Path
            Directory for web UI.

        Returns
        -------
        ServerContext
            Context manager for the running servers.

        Raises
        ------
        RuntimeError
            If artifact not found or setup fails.
        """
        # Validate artifact
        commit_hash = job.commit_hash.value
        artifact_path = builds_dir / commit_hash[:8] / "latest" / "pico_limbo"
        if not artifact_path.exists():
            raise RuntimeError(f"Artifact not found: {artifact_path}")

        # Stage the schematic (fail fast before any subprocess is started)
        use_builtin_fixture = use_builtin_visual_fixture and not job.schematic_file
        staged_schematic = self._stage_schematic(
            job,
            proxy_dir,
            use_builtin_visual_fixture=use_builtin_fixture,
        )

        # Start proxy if needed
        proxy = self._proxy_factory.create(job.proxy_type)
        proxy_proc: subprocess.Popen[str] | None = None
        pico_limbo_proc: subprocess.Popen[str] | None = None
        proxy_log_reader: ProcessLogReader | None = None

        if job.proxy_type != ProxyType.NONE and proxy is not None:
            # Download jar if needed
            jar_path = proxy.download_if_needed()
            # Start proxy
            proxy_proc = proxy.start(
                config_dir=proxy_dir,
                pico_limbo_port=PICO_LIMBO_INTERNAL_PORT,
                jar_path=jar_path,
                plugins=job.plugins or [],
            )
            proxy_log_reader = ProcessLogReader(proxy_proc, "proxy")
            proxy_log_reader.start()

        # Regenerate client configuration from scratch for each job.
        client_dir = game_directory if game_directory is not None else proxy_dir
        self._config.write_servers_dat(
            client_dir / "servers.dat",
            [ServerEntry(address=SERVER_ADDRESS, name="pico_limbo")],
        )
        self._config.write_options_txt(
            client_dir / "options.txt",
            job.mc_version,
        )
        # PicoLimbo server config: behind the proxy it must bind the internal
        # port (the proxy owns the public 25565); in direct mode the default
        # bind applies, so the key is omitted.
        bind = (
            f"127.0.0.1:{PICO_LIMBO_INTERNAL_PORT}"
            if job.proxy_type != ProxyType.NONE
            else None
        )
        server_config = build_server_config(
            schematic_file=(
                str(staged_schematic) if staged_schematic is not None else None
            ),
            view_distance=job.view_distance,
            bind=bind,
            spawn_position=(
                BUILTIN_VISUAL_SPAWN_POSITION if use_builtin_fixture else None
            ),
            spawn_rotation=(
                BUILTIN_VISUAL_SPAWN_ROTATION if use_builtin_fixture else None
            ),
        )
        self._config.write_server_toml(
            proxy_dir / SERVER_CONFIG_FILENAME, server_config
        )

        # Start PicoLimbo subprocess
        pico_limbo_proc = self._start_pico_limbo(
            artifact_path=artifact_path,
            config_path=proxy_dir / SERVER_CONFIG_FILENAME,
            proxy_port=PICO_LIMBO_INTERNAL_PORT,
            mc_version=str(job.mc_version),
            login_wait_timeout=job.login_wait_timeout,
        )

        connection_monitor = ProcessLogMonitor(pico_limbo_proc)
        connection_monitor.start()
        return ServerContext(
            proxy,
            proxy_proc,
            pico_limbo_proc,
            lambda: self._cleanup(proxy, proxy_proc, pico_limbo_proc),
            connection_monitor=connection_monitor,
            log_readers=[proxy_log_reader] if proxy_log_reader is not None else [],
        )

    def _stage_schematic(
        self,
        job: Job,
        proxy_dir: Path,
        *,
        use_builtin_visual_fixture: bool = False,
    ) -> Path | None:
        """Copy an uploaded or built-in schematic into the stage directory."""
        if job.schematic_file:
            safe_name = Path(job.schematic_file).name
            source = SCHEMATICS_DIR / safe_name
            if not source.is_file():
                raise RuntimeError(
                    f"Schematic file not found: {job.schematic_file} "
                    f"(looked in {SCHEMATICS_DIR})"
                )
        elif use_builtin_visual_fixture:
            source = BUILTIN_VISUAL_FIXTURE
            safe_name = source.name
            if not source.is_file():
                raise RuntimeError(f"Built-in visual fixture not found: {source}")
        else:
            return None

        dest = proxy_dir / safe_name
        shutil.copy2(str(source), str(dest))
        logger.info("Copied schematic %s to %s", safe_name, dest)
        return dest

    def _start_pico_limbo(
        self,
        artifact_path: Path,
        config_path: Path,
        proxy_port: int,
        mc_version: str,
        login_wait_timeout: int,
    ) -> subprocess.Popen[str]:
        """Start PicoLimbo subprocess.

        Parameters
        ----------
        artifact_path : Path
            Path to the PicoLimbo binary.
        config_path : Path
            Path to the generated ``server.toml`` (passed via ``--config``).
        proxy_port : int
            Port the proxy is listening on.
        mc_version : str
            Minecraft version string.
        login_wait_timeout : int
            Login wait timeout in seconds.

        Returns
        -------
        subprocess.Popen[str]
            The running PicoLimbo process.
        """
        env = os.environ.copy()
        env["PICO_LIMBO_PROXY_PORT"] = str(proxy_port)
        env["PICO_LIMBO_MC_VERSION"] = mc_version
        env["PICO_LIMBO_LOGIN_WAIT_TIMEOUT"] = str(login_wait_timeout)

        proc = subprocess.Popen(
            [str(artifact_path), "--config", str(config_path)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return proc

    def _cleanup(
        self,
        proxy: "ProxyManager | None",
        proxy_proc: subprocess.Popen[str] | None,
        pico_limbo_proc: subprocess.Popen[str] | None,
    ) -> None:
        """Cleanup proxy and PicoLimbo subprocess.

        Parameters
        ----------
        proxy : ProxyManager | None
            The proxy manager instance.
        proxy_proc : subprocess.Popen[str] | None
            The proxy process.
        pico_limbo_proc : subprocess.Popen[str] | None
            The PicoLimbo process.
        """
        # Kill PicoLimbo first
        if pico_limbo_proc and pico_limbo_proc.poll() is None:
            logger.info("Terminating PicoLimbo subprocess")
            pico_limbo_proc.terminate()
            try:
                pico_limbo_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                logger.warning("PicoLimbo did not terminate, killing")
                pico_limbo_proc.kill()

        # Stop the proxy (if any)
        self._stop_proxy(proxy, proxy_proc)

    def _stop_proxy(
        self,
        proxy: ProxyManager | None,
        proxy_proc: subprocess.Popen[str] | None,
    ) -> None:
        """Stop the proxy process.

        Uses the proxy manager's stop method when available,
        falls back to direct process termination.

        Parameters
        ----------
        proxy : ProxyManager | None
            The proxy manager instance.
        proxy_proc : subprocess.Popen[str] | None
            The proxy process.
        """
        if proxy is None:
            return

        if hasattr(proxy, "stop") and proxy_proc is not None:
            try:
                proxy.stop(proxy_proc)
                logger.info("Stopped proxy via manager")
            except Exception:
                logger.warning("Proxy manager stop failed, using direct kill")
                self._direct_kill(proxy_proc)
        elif proxy_proc is not None:
            self._direct_kill(proxy_proc)

    def _direct_kill(self, proc: subprocess.Popen[str]) -> None:
        """Directly kill a process.

        Parameters
        ----------
        proc : subprocess.Popen[str]
            The process to kill.
        """
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
