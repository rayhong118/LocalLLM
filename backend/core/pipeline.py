import logging
import os
import re
import json
import glob
from datetime import datetime, timezone, timedelta

from browser_use import Agent
from browser_use.agent.views import MessageCompactionSettings

from backend import config
from backend.database.session import SessionLocal
from backend.database.models import Task as DBTask, Output
from backend.services.llm import JsonStrippingChatLMStudio
from backend.services.context import get_relevant_context_str, format_bound_context_str, select_skill_with_llm
from backend.automation.skills import controller, get_skill_descriptions
from backend.automation.browser_utils import cleanup_headless_chrome

from backend.core.prompts import PLANNER_SYSTEM, CAVEMAN_PROTOCOL_TEMPLATE, STALL_WARNING, REDIRECT_MSG_TEMPLATE
from backend.core.evaluator import evaluate_result
from backend.core.browser import ManagedBrowser
from backend.core.plugin import PluginRegistry
from backend.core.notifier import send_telegram_notification

# --- Logging ---
LOG_DIR = "logs"
LOG_RETENTION_DAYS = 14

# --- Planner ---
MAX_PLAN_LINES = 8
PLANNER_OPTIONS = {"temperature": 0.1, "num_ctx": 4096, "num_predict": 512}
FORBIDDEN_PLAN_PATTERNS = [r'(?:^\d+\.\s*)?extract\s*:', r'\bextract\b.*tool']

# --- Agent ---
AGENT_STEP_TIMEOUT = 600
MAX_CLICKABLE_ELEMENTS_LENGTH = 5000

# --- Stall detection ---
NO_THINKING = "No thinking"
NO_THINKING_STALL_THRESHOLD = 3
STALL_INTERVENTION_THRESHOLD = 2
STALL_ABORT_THRESHOLD = 8

# --- Results ---
PREFLIGHT_FATAL = "PREFLIGHT_FATAL"
NO_RESULT_TEXT = "No result extracted"


class _TaskCancelledError(Exception):
    """Internal control-flow signal when a task was cancelled before execution began."""
    pass


class AgentPipeline:
    def __init__(self, task_id: int, prompt: str):
        self.task_id = task_id
        self.prompt = prompt
        self.log_path = None
        self.file_handler = None
        self.db = None
        self.task = None
        self.agent = None
        self.managed_browser = None
        self.llm = None
        self.plan_lines = []
        self.stall_count = 0
        self.no_thinking_count = 0
        self.last_action_sig = None
        self.site_key = None
        self.context_str = ""
        self.orchestrated_plan = ""
        self.pre_flight_data = ""

    async def run(self):
        try:
            await self.setup()
            await self.resolve_context()

            plugin = PluginRegistry.get_plugin(self.site_key)
            if not plugin or getattr(plugin, "requires_browser", True):
                await self._start_browser()
            else:
                self.log(f"Plugin '{self.site_key}' does not require a browser; skipping Chrome startup.")

            self.pre_flight_data = await self.pre_flight()
            if self.pre_flight_data == PREFLIGHT_FATAL:
                raise RuntimeError(
                    f"Pre-flight failed: plugin '{self.site_key}' returned no data (likely LLM errors). "
                    "Check LM Studio server status and resource availability."
                )

            history = None
            if self.pre_flight_data:
                self.log("Pre-flight produced complete report; skipping planner and browser agent execution loop.")
            else:
                if not self.managed_browser:
                    await self._start_browser()
                await self.build_plan()
                history = await self.execute()
            await self.evaluate(history)
        except _TaskCancelledError:
            self.log(f"Task #{self.task_id} was already CANCELLED; aborting pipeline cleanly.")
        except Exception as e:
            await self.handle_fatal_error(e)
        finally:
            await self.cleanup()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _cleanup_old_logs(self, max_age_days: int = LOG_RETENTION_DAYS):
        """Delete log files older than max_age_days from the logs/ directory."""
        cutoff = datetime.now() - timedelta(days=max_age_days)
        removed = 0
        for path in glob.glob(os.path.join(LOG_DIR, "*.log")):
            try:
                if datetime.fromtimestamp(os.path.getmtime(path)) < cutoff:
                    os.remove(path)
                    removed += 1
            except Exception:
                pass
        if removed:
            logging.info(f"[setup] Cleaned up {removed} log file(s) older than {max_age_days} days.")

    async def setup(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        self._cleanup_old_logs()

        run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = f"{LOG_DIR}/{run_timestamp}_task_{self.task_id}.log"

        # Configure logging for this run
        self.file_handler = logging.FileHandler(self.log_path, encoding='utf-8')
        self.file_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
        self.file_handler.setLevel(logging.INFO)
        logging.getLogger().addHandler(self.file_handler)

        self.log(f"=== AGENT RUN STARTED ===\nTask ID: {self.task_id}\nPrompt: {self.prompt}\nTimestamp: {run_timestamp}\n\n")

        self.db = SessionLocal()
        self.task = self.db.query(DBTask).filter(DBTask.id == self.task_id).first()
        if not self.task:
            raise ValueError(f"Task {self.task_id} not found in database")

        if self.task.status == "CANCELLED":
            raise _TaskCancelledError()

        if self.task.status != "RUNNING" or not self.task.started_at:
            self.task.status = "RUNNING"
            self.task.started_at = self.task.started_at or datetime.now(timezone.utc).replace(tzinfo=None)
            self.db.commit()

        self.llm = JsonStrippingChatLMStudio(
            model=config.LLM_MODEL,
            base_url=config.LLM_BASE_URL,
            api_key=config.LLM_API_KEY,
            timeout=config.LLM_TIMEOUT,
            temperature=config.TEMPERATURE,
            context_window=config.CONTEXT_WINDOW,
        )
        self.llm.log_path = self.log_path

    async def _start_browser(self):
        cleanup_headless_chrome()
        self.managed_browser = ManagedBrowser()
        if await self.managed_browser.start():
            self.log("Diagnostic: Browser initialized and reset.")
        else:
            self.log("Diagnostic: Browser initialization failed or no active page.")

    # ------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------

    async def resolve_context(self):
        """Resolve bound/relevant context and the site plugin key (required by pre-flight)."""
        self.log("\n--- ORCHESTRATOR STEP ---")
        bound_contexts = getattr(self.task, "contexts", []) if self.task else []
        if bound_contexts:
            self.context_str, self.site_key = format_bound_context_str(bound_contexts, self.prompt, self.log_path)
            self.log(f"Context Evaluator: Applied {len(bound_contexts)} bound context(s). Site Plugin: '{self.site_key or 'NONE'}'")
        else:
            self.context_str, self.site_key = await get_relevant_context_str(self.db, self.prompt, self.log_path)

        # If site plugin is not yet resolved, use LLM skill selection against available skill descriptions
        if not self.site_key:
            self.site_key = await select_skill_with_llm(self.prompt, self.log_path)
            if self.site_key:
                self.log(f"Context Evaluator: LLM matched site plugin '{self.site_key}' from skill descriptions.")

    async def build_plan(self):
        """Ask the LLM planner for a numbered step plan for the browser agent."""
        try:
            planner_messages = [
                {"role": "system", "content": PLANNER_SYSTEM.format(skill_list=get_skill_descriptions())},
                {"role": "user", "content": f"Context:\n{self.context_str}\n\nTask:\n{self.prompt}"},
            ]
            plan_resp = await self.llm.get_client().chat(
                model=config.LLM_MODEL,
                messages=planner_messages,
                options=PLANNER_OPTIONS,
            )
            raw_plan = (plan_resp.message.content or "").strip()

            # Security: filter forbidden steps first, then truncate, so plan_lines matches the final plan
            clean_lines = []
            for line in raw_plan.split('\n'):
                if any(re.search(pat, line.strip(), re.IGNORECASE) for pat in FORBIDDEN_PLAN_PATTERNS):
                    self.log(f"Orchestrator: Stripped forbidden extract step: {line.strip()}")
                else:
                    clean_lines.append(line)
            clean_lines = clean_lines[:MAX_PLAN_LINES]

            self.orchestrated_plan = '\n'.join(clean_lines)
            self.plan_lines = [
                re.sub(r'^\d+\.\s*', '', line).strip()
                for line in clean_lines
                if re.match(r'^\d+\.', line.strip())
            ]

            if not self.plan_lines:
                self.log("Orchestrator WARNING: Plan has no numbered steps. Falling back to original prompt.")
                self.orchestrated_plan = self.prompt
            else:
                # Inject constraints
                combined = f"{self.context_str or ''}\n{self.prompt or ''}"
                prohibitions = [
                    line.strip() for line in combined.split('\n')
                    if line.strip().startswith(("FORBIDDEN:", "MANDATORY:")) and line.strip() not in self.orchestrated_plan
                ]
                if prohibitions:
                    self.orchestrated_plan += "\n\n" + "\n".join(prohibitions)

            self.log(f"Orchestrated Plan:\n{self.orchestrated_plan}\n\n")
        except Exception as e:
            self.log(f"Orchestrator failed: {e}\nFalling back to original prompt.\n\n")
            self.orchestrated_plan = self.prompt
            self.plan_lines = []

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------

    async def pre_flight(self) -> str:
        """
        Run the site plugin's pre-flight automation.
        Returns the report string, "" if no plugin / plugin crashed (fall back to agent),
        or PREFLIGHT_FATAL if the plugin ran but produced nothing.
        """
        plugin = PluginRegistry.get_plugin(self.site_key)
        if not plugin:
            return ""

        self.log(f"\n--- PRE-FLIGHT HAND-OFF: '{self.site_key}' plugin ---")
        try:
            browser_session = self.managed_browser.get_session() if self.managed_browser else None
            data = await plugin.run_pre_flight(
                browser_session,
                self.prompt,
                self.context_str,
                self.log_path,
                self.llm
            )
        except Exception as e:
            self.log(f"PRE-FLIGHT failure for '{self.site_key}': {e}")
            return PREFLIGHT_FATAL

        if data:
            self.log(f"PRE-FLIGHT SUCCESS: Data injected for '{self.site_key}' plugin.")
            return data
        self.log(f"PRE-FLIGHT FAILED: Plugin '{self.site_key}' returned no data (likely LLM errors).")
        return PREFLIGHT_FATAL

    async def execute(self):
        prompt_for_agent = self.orchestrated_plan
        self.agent = Agent(
            task=prompt_for_agent,
            llm=self.llm,
            browser=self.managed_browser.get_session(),
            controller=controller,
            use_vision=False,
            max_steps=config.MAX_STEPS,
            max_failures=config.MAX_FAILURES,
            llm_timeout=config.LLM_TIMEOUT,
            step_timeout=AGENT_STEP_TIMEOUT,
            extend_system_message=CAVEMAN_PROTOCOL_TEMPLATE.format(prompt_for_agent=prompt_for_agent),
            max_actions_per_step=1,
            include_attributes=["title", "type", "role", "placeholder"],
            max_clickable_elements_length=MAX_CLICKABLE_ELEMENTS_LENGTH,
            register_new_step_callback=self._on_new_step,
            message_compaction=MessageCompactionSettings(enabled=False),
            loop_detection_enabled=True,
            loop_detection_window=5,
            planning_replan_on_stall=2,
        )

        try:
            return await self.agent.run(max_steps=config.MAX_STEPS)
        except Exception as e:
            self.log(f"\nAgent execution interrupted: {e}")
            return getattr(self.agent, 'history', None)

    async def _on_new_step(self, agent_state, model_output, step_number):
        try:
            await self.managed_browser.prepare_step()

            if self.plan_lines and step_number <= len(self.plan_lines):
                await self.managed_browser.inject_plan(step_number, self.plan_lines[step_number - 1], len(self.plan_lines))

            # Log step details
            thinking = getattr(model_output, "thinking", None) or NO_THINKING
            actions = getattr(model_output, "action", None) or []

            self.log(f"\n[Step {step_number}]\nTHINKING: {thinking}")
            for act in actions:
                self.log(f"ACTION: {act.model_dump_json(exclude_none=True)}")

            # Stall detection: identical consecutive actions or repeated missing thinking
            current_sig = ""
            if actions:
                try:
                    current_sig = json.dumps([a.model_dump(exclude_none=True) for a in actions], sort_keys=True)
                except Exception as e:
                    self.log(f"Stall detection: failed to serialize actions: {e}")

            is_stalled = bool(current_sig) and current_sig == self.last_action_sig
            self.no_thinking_count = self.no_thinking_count + 1 if thinking == NO_THINKING else 0
            if self.no_thinking_count >= NO_THINKING_STALL_THRESHOLD:
                is_stalled = True
                self.log(f"--- NO-THINKING STALL (count={self.no_thinking_count}) ---")

            if is_stalled:
                self.stall_count += 1
            else:
                self.stall_count = 0
                await self.managed_browser.clear_stall()

            self.last_action_sig = current_sig

            if self.stall_count >= STALL_INTERVENTION_THRESHOLD:
                warning = STALL_WARNING.format(stall_count=self.stall_count)
                self.log(f"--- STALL INTERVENTION (count={self.stall_count}) ---\n{warning}")
                await self.managed_browser.inject_stall(warning)
                self.agent.add_new_task(REDIRECT_MSG_TEMPLATE.replace("{{stall_count}}", str(self.stall_count)))

            if self.stall_count >= STALL_ABORT_THRESHOLD:
                self.log(f"--- HARD ABORT (stall={self.stall_count}) ---")
                self.agent.state.stopped = True

        except Exception as e:
            self.log(f"Step callback error (step {step_number}): {e}")

    # ------------------------------------------------------------------
    # Evaluation & reporting
    # ------------------------------------------------------------------

    def _extract_final_result(self, history) -> str:
        # When pre-flight produced a full summary, use it directly instead of
        # the agent's token-limited re-generation which truncates the output.
        if self.pre_flight_data:
            return self.pre_flight_data
        if not history:
            return NO_RESULT_TEXT

        final_res = history.final_result()
        if final_res:
            return final_res
        last_match = next((h.result[-1].extracted_content for h in reversed(history.history) if h.result), None)
        return last_match or NO_RESULT_TEXT

    async def evaluate(self, history):
        final_res = self._extract_final_result(history)
        status = await evaluate_result(self.prompt, final_res, history, self.log_path, site_key=self.site_key or "")

        self.task.status = status
        self.db.add(Output(task_id=self.task_id, content=final_res))
        self.log(f"Final Task Outcome: {status}\nFinal Result: {final_res}")
        self.db.commit()

        parent = self._get_parent()
        self._apply_retention(parent)

        is_silent_no_result = getattr(self.task, "silent_if_no_result", False) or getattr(parent, "silent_if_no_result", False)
        if is_silent_no_result and status == "NO_RESULT":
            if self._should_notify():
                self.log(f"Telegram notification skipped: Task #{self.task_id} returned NO_RESULT and silent_if_no_result is True.")
            return
        await self._notify(status, final_res)

    async def handle_fatal_error(self, e):
        self.log(f"\nFATAL AGENT ERROR: {e}")
        if not self.task:
            return

        try:
            # The session may be in a failed state if the error came from a DB operation
            self.db.rollback()
            self.task.status = "FAILED"
            self.db.add(Output(task_id=self.task_id, content=str(e)))
            self.db.commit()
        except Exception as db_err:
            self.log(f"Failed to persist FAILED status: {db_err}")

        self._apply_retention(self._get_parent())
        await self._notify("FAILED", f"Error: {e}")

    def _get_parent(self):
        if not (self.task and self.task.parent_id and self.db):
            return None
        try:
            return self.db.query(DBTask).filter(DBTask.id == self.task.parent_id).first()
        except Exception as e:
            self.log(f"Failed to load parent task #{self.task.parent_id}: {e}")
            return None

    def _apply_retention(self, parent):
        """Auto-cleanup older runs if the parent recurring task has retention configured."""
        if not (parent and getattr(parent, "max_history_runs", None)):
            return
        try:
            from backend.services.task_cleanup import cleanup_old_task_runs
            cleaned = cleanup_old_task_runs(self.db, parent.id, parent.max_history_runs)
            if cleaned:
                self.log(f"Auto-cleanup: purged {cleaned} older run(s) for parent task #{parent.id} (retention: {parent.max_history_runs})")
        except Exception as e:
            self.log(f"Auto-cleanup error: {e}")

    def _should_notify(self) -> bool:
        return getattr(config, "TELEGRAM_NOTIFY_ALL", False) or self.task.parent_id is not None

    async def _notify(self, status: str, content: str):
        if not self._should_notify():
            return
        duration_seconds = None
        if self.task and getattr(self.task, "started_at", None):
            try:
                now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
                duration_seconds = max(0.0, (now_utc - self.task.started_at).total_seconds())
            except Exception:
                pass
        await send_telegram_notification(
            task_id=self.task_id,
            prompt=self.prompt,
            status=status,
            result_content=content,
            duration_seconds=duration_seconds,
        )

    # ------------------------------------------------------------------
    # Teardown & logging
    # ------------------------------------------------------------------

    async def cleanup(self):
        self.log("\n=== AGENT RUN FINISHED ===")
        if self.file_handler:
            logging.getLogger().removeHandler(self.file_handler)
            # Close explicitly so the log file isn't left locked (Windows blocks deleting open files)
            self.file_handler.close()
            self.file_handler = None
        if self.managed_browser:
            await self.managed_browser.stop()
        if self.db:
            self.db.close()

    def log(self, message: str):
        handler = self.file_handler
        if handler and handler.stream:
            # Reuse the run's FileHandler stream instead of reopening the file for every message
            handler.acquire()
            try:
                handler.stream.write(f"{message}\n")
                handler.flush()
            finally:
                handler.release()
        elif self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(f"{message}\n")
        try:
            print(message)
        except UnicodeEncodeError:
            # Console encoding (e.g. cp1252 on Windows) can't render emoji in reports
            print(message.encode("ascii", "replace").decode("ascii"))
