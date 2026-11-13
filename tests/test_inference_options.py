"""Offline inference configuration, client payload, and CLI tests. No clinical files."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from copy import deepcopy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from evaluation.drg_pilot import RunConfigurationError, bind_retry, bind_run
from llm.inference_options import request_kwargs, resolve_inference_settings, retry_settings
from llm.inference_options import REASONING_OPTIONS
from test_drg_pilot import generated_result, synthetic_samples


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("capstone_pipeline_cli", ROOT / "scripts/run_pipeline.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class InferenceOptionsTests(unittest.TestCase):
    def test_model_defaults_and_legacy_presets_are_unchanged(self):
        original = deepcopy(REASONING_OPTIONS)
        for model in ("glm-5.3", "glm", "zai-org/GLM-5.3"):
            self.assertEqual(resolve_inference_settings(model), {
                "reasoning": "glm-low", "extra_body": original["glm-low"], "temperature": 0,
            })
        self.assertEqual(resolve_inference_settings("deepseek-v4.1-flash"), {
            "reasoning": "none", "extra_body": None, "temperature": 0,
        })
        for name in original:
            self.assertEqual(resolve_inference_settings("glm-5.3", reasoning=name)["extra_body"], original[name])
        settings = resolve_inference_settings("glm-5.3")
        settings["extra_body"]["thinking"]["type"] = "changed"
        self.assertEqual(REASONING_OPTIONS, original)

    def test_glm_direct_effort_template_controls_and_sampling(self):
        settings = resolve_inference_settings(
            "glm-5.3", reasoning="none", reasoning_effort="high", reasoning_effort_location="chat-template",
            clear_thinking=True, temperature=1, top_p=.95, top_k=64, seed=598,
        )
        self.assertEqual(settings["extra_body"], {
            "chat_template_kwargs": {"reasoning_effort": "high", "clear_thinking": True}, "top_k": 64,
        })
        payload = request_kwargs(settings, 16000)
        self.assertEqual(payload["temperature"], 1)
        self.assertEqual(payload["top_p"], .95)
        self.assertEqual(payload["seed"], 598)
        self.assertEqual(payload["max_tokens"], 16000)
        self.assertNotIn("reasoning", payload)
        self.assertFalse(resolve_inference_settings("glm-5.3", clear_thinking=False)["extra_body"]
                         ["chat_template_kwargs"]["clear_thinking"])

    def test_deepseek_numeric_categorical_and_thinking_off(self):
        for effort in ("1", "50", "100"):
            self.assertEqual(resolve_inference_settings("deepseek-v4.1-flash", reasoning_effort=effort)
                             ["extra_body"]["reasoning_effort"], int(effort))
        for effort in ("low", "medium", "high", "max"):
            self.assertEqual(resolve_inference_settings("deepseek-v4.1-flash", reasoning_effort=effort)
                             ["extra_body"]["reasoning_effort"], effort)
        self.assertEqual(resolve_inference_settings("deepseek-v4.1-flash", thinking="disabled")["extra_body"],
                         {"thinking": {"type": "disabled"}})

    def test_default_overrides_remove_fields_and_explicit_effort_wins(self):
        self.assertIsNone(resolve_inference_settings(
            "glm-5.3", reasoning_effort="default", thinking="default")["extra_body"])
        self.assertEqual(resolve_inference_settings("glm-5.3", reasoning_effort="max")["extra_body"],
                         {"thinking": {"type": "enabled"}, "reasoning_effort": "max"})

    def test_invalid_values_and_conflicting_controls_fail_locally(self):
        cases = [
            ("glm-5.3", {"reasoning_effort": "50"}), ("glm-5.3", {"reasoning_effort": "medium"}),
            ("glm-5.3", {"thinking": "disabled"}),
            ("deepseek-v4.1-flash", {"reasoning_effort": "0"}),
            ("deepseek-v4.1-flash", {"reasoning_effort": "101"}),
            ("deepseek-v4.1-flash", {"reasoning_effort": "50.5"}),
            ("deepseek-v4.1-flash", {"reasoning_effort": "50", "thinking": "disabled"}),
            ("deepseek-v4.1-flash", {"clear_thinking": True}),
            ("glm-5.3", {"reasoning_effort_location": "chat-template"}),
        ]
        cases += [("glm-5.3", kwargs) for kwargs in (
            {"temperature": -1}, {"temperature": 2.1}, {"temperature": float("nan")},
            {"top_p": 0}, {"top_p": 1.01}, {"top_p": float("inf")}, {"top_k": 0}, {"seed": -1},
        )]
        for model, kwargs in cases:
            with self.subTest(model=model, kwargs=kwargs), self.assertRaises(ValueError):
                resolve_inference_settings(model, **kwargs)

    def test_manifests_reject_each_changed_control_but_preserve_legacy_shapes(self):
        base = resolve_inference_settings("glm-5.3")
        self.assertEqual(retry_settings(base, 8000), {
            "reasoning": "glm-low", "extra_body": REASONING_OPTIONS["glm-low"], "max_tokens": 8000,
        })
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            settings = {**base, "max_tokens": 8000}
            bind_run(run, synthetic_samples(), "glm-5.3", "synthetic prompt", settings=settings)
            bind_run(run, synthetic_samples(), "glm-5.3", "synthetic prompt", settings=settings)
            for kwargs in ({"temperature": 1}, {"top_p": .95}, {"top_k": 64}, {"seed": 598},
                           {"reasoning_effort": "high"}, {"clear_thinking": True}, {"max_tokens": 16000}):
                with self.subTest(kwargs=kwargs), self.assertRaises(RunConfigurationError):
                    options = {k: v for k, v in kwargs.items() if k != "max_tokens"}
                    changed = {**resolve_inference_settings("glm-5.3", **options),
                               "max_tokens": kwargs.get("max_tokens", 8000)}
                    bind_run(run, synthetic_samples(), "glm-5.3", "synthetic prompt", settings=changed)
            policy = {"max_attempts": 3, **retry_settings(base, 8000)}
            bind_retry(run, policy)
            bind_retry(run, policy)
            with self.assertRaises(RunConfigurationError):
                bind_retry(run, {**policy, "max_tokens": 16000})


class CliTests(unittest.TestCase):
    def test_preview_never_reads_inputs_env_or_initializes_sdk(self):
        with patch.object(cli, "load_samples", side_effect=AssertionError("No data access")), \
                patch.object(cli, "run_preflight", side_effect=AssertionError("No data access")), \
                patch("sys.argv", ["run_pipeline.py", "--model", "deepseek-v4.1-flash", "--reasoning-effort", "50",
                                   "--temperature", "1", "--top-p", ".95", "--show-request-settings"]), \
                redirect_stdout(io.StringIO()) as output:
            cli.main()
        preview = json.loads(output.getvalue())
        self.assertEqual(preview["original_request_options"]["extra_body"]["reasoning_effort"], 50)
        self.assertNotIn("messages", preview)

    def test_invalid_cli_settings_exit_before_data_access(self):
        for argv in (["--model", "glm-5.3", "--reasoning-effort", "100"], ["--top-p", "nan"],
                     ["--max-attempts", "0"], ["--limit", "0"], ["--retry-max-tokens", "-1"],
                     ["--max-tokens", "0"], ["--timeout", "inf"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                cli.parse_args(argv)
            self.assertEqual(error.exception.code, 2)

    def test_changed_retry_policy_is_rejected_before_any_original_request(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            args = cli.parse_args(["--limit", "5", "--max-attempts", "1", "--run-name", "synthetic-policy"])
            run = root / "derived/llm_eval/runs/synthetic-policy"
            run.mkdir(parents=True)
            bind_retry(run, {"max_attempts": 3, **retry_settings(args.inference_settings, 8000)})
            stack.enter_context(patch.object(cli, "parse_args", return_value=args))
            stack.enter_context(patch.object(cli, "REPO_ROOT", root))
            stack.enter_context(patch.object(cli, "DERIVED_ROOT", root / "derived"))
            stack.enter_context(patch.object(cli, "load_samples", return_value=synthetic_samples()))
            stack.enter_context(patch.object(cli, "run_preflight", return_value=[]))
            stack.enter_context(patch.object(cli, "print_report", return_value=True))
            generate = stack.enter_context(patch.object(cli, "generate"))
            compile_adapter = stack.enter_context(patch.object(cli, "compile_adapter"))
            with self.assertRaises(RunConfigurationError):
                cli.main()
            generate.assert_not_called()
            compile_adapter.assert_not_called()


@unittest.skipUnless(importlib.util.find_spec("openai"), "Optional client SDK required for mock payload tests")
class ClientTests(unittest.TestCase):
    def test_exact_payload_and_input_isolation_with_no_network(self):
        from llm.lumen_client import code_encounter

        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{}'), finish_reason="stop")],
                                   usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20))
        create = Mock(return_value=response)
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        settings = resolve_inference_settings("deepseek-v4.1-flash", reasoning_effort="50", temperature=1,
                                              top_p=.95, seed=598)
        with patch("llm.lumen_client.get_client", side_effect=AssertionError("No key or network")):
            code_encounter({"input": {"discharge_summary": "SYNTHETIC clinical text"}, "reference": "NEVER SEND"},
                           client=client, model="deepseek-v4.1-flash", system_prompt="synthetic prompt",
                           **request_kwargs(settings, 16000))
        sent = create.call_args.kwargs
        self.assertEqual(sent["temperature"], 1)
        self.assertEqual(sent["top_p"], .95)
        self.assertEqual(sent["seed"], 598)
        self.assertEqual(sent["extra_body"], {"reasoning_effort": 50})
        self.assertNotIn("NEVER SEND", json.dumps(sent))

    def test_null_content_preserves_finish_reason_for_truncation_retries(self):
        from llm.lumen_client import code_encounter

        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None), finish_reason="length")],
                                   usage=SimpleNamespace(prompt_tokens=10, completion_tokens=8000))
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(return_value=response))))
        result = code_encounter({"input": {"discharge_summary": "SYNTHETIC"}}, client=client)
        self.assertIsNone(result["parsed"])
        self.assertEqual(result["finish_reason"], "length")

    def test_legacy_client_payload_omits_new_optional_fields(self):
        from llm.lumen_client import code_encounter

        create = Mock(return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{}'), finish_reason="stop")], usage=None))
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        code_encounter({"input": {"discharge_summary": "SYNTHETIC"}}, client=client)
        self.assertNotIn("top_p", create.call_args.kwargs)
        self.assertNotIn("seed", create.call_args.kwargs)
        self.assertEqual(create.call_args.kwargs["temperature"], 0)
        self.assertEqual(create.call_args.kwargs["extra_body"], REASONING_OPTIONS["glm-low"])

    def test_runner_propagates_options_to_original_retry_and_rerun(self):
        for model, effort in (("glm-5.3", "high"), ("deepseek-v4.1-flash", "50")):
            with self.subTest(model=model), tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
                root = Path(directory)
                args = cli.parse_args(["--model", model, "--limit", "5", "--run-name", "synthetic-config",
                                       "--reasoning", "none", "--reasoning-effort", effort, "--temperature", "1",
                                       "--top-p", ".95", "--top-k", "64", "--seed", "598", "--max-tokens", "16000",
                                       "--retry-max-tokens", "24000", "--rerun-invalid-principal", "neutral"])
                stack.enter_context(patch.object(cli, "parse_args", return_value=args))
                stack.enter_context(patch.object(cli, "REPO_ROOT", root))
                stack.enter_context(patch.object(cli, "DERIVED_ROOT", root / "derived"))
                stack.enter_context(patch.object(cli, "load_samples", return_value=synthetic_samples()))
                stack.enter_context(patch.object(cli, "run_preflight", return_value=[]))
                stack.enter_context(patch.object(cli, "print_report", return_value=True))
                stack.enter_context(patch.object(cli, "compile_adapter"))
                stack.enter_context(patch.object(cli, "load_order_file", return_value={}))
                stack.enter_context(patch.object(cli, "load_ms_drg_table", return_value=({}, {})))
                stack.enter_context(patch.object(cli, "pending_retries", return_value=1))
                stack.enter_context(patch.object(cli, "pending_reruns", return_value=["synthetic-1"]))
                stack.enter_context(patch.object(cli, "generate", side_effect=lambda samples, run, call, n: {
                    "synthetic-1": {"result": call({"input": {"discharge_summary": "SYNTHETIC"}})}}))
                def call_once(samples, run, outcomes, *rest):
                    call = next(value for value in rest if callable(value))
                    call({"input": {"discharge_summary": "SYNTHETIC"}})
                stack.enter_context(patch.object(cli, "retry_cut_off", side_effect=call_once))
                stack.enter_context(patch.object(cli, "rerun_invalid_principal", side_effect=call_once))
                stack.enter_context(patch.object(cli, "evaluate", return_value=([], {
                    "weight_delta_vs_regrouped_reference": {"mean": 0}, "generated_grouped_ok": 0,
                    "exact_matches_regrouped_reference": 0, "comparable": 0, "with_model_procedures": {
                        "exact_matches_regrouped_reference": 0, "comparable": 0,
                        "weight_delta_vs_regrouped_reference": {"mean": 0}},
                }, [])))
                report = stack.enter_context(patch.object(cli, "write_reports"))
                client = Mock()
                factory = stack.enter_context(patch("llm.lumen_client.get_client", return_value=client))
                client.with_options.return_value = client
                coder = stack.enter_context(patch("llm.lumen_client.code_encounter", return_value=generated_result()))
                stack.enter_context(redirect_stdout(io.StringIO()))
                cli.main()
                self.assertEqual(coder.call_count, 3)
                for index, call in enumerate(coder.call_args_list):
                    self.assertEqual(call.kwargs["temperature"], 1)
                    self.assertEqual(call.kwargs["top_p"], .95)
                    self.assertEqual(call.kwargs["seed"], 598)
                    self.assertEqual(call.kwargs["extra_body"]["top_k"], 64)
                    self.assertEqual(call.kwargs["max_tokens"], 16000 if index == 0 else 24000)
                    self.assertEqual(call.kwargs["extra_body"]["reasoning_effort"], "high" if model == "glm-5.3" else 50)
                self.assertEqual(factory.call_count, 3)
                self.assertEqual(report.call_args.args[3]["inference_settings"]["top_p"], .95)
                policy = json.loads((root / "derived/llm_eval/runs/synthetic-config/retry_manifest.json").read_text())
                self.assertEqual(policy["temperature"], 1)
                self.assertEqual(policy["seed"], 598)


class PresencePenaltyTests(unittest.TestCase):
    def test_presence_penalty_is_sent_only_when_set_and_in_range(self):
        settings = resolve_inference_settings("qwen3.6-35b-a3b", temperature=1, top_p=0.95, top_k=20, presence_penalty=1.5)
        self.assertEqual(settings["extra_body"], {"top_k": 20, "presence_penalty": 1.5})
        self.assertIsNone(resolve_inference_settings("qwen3.6-35b-a3b")["extra_body"])
        with self.assertRaises(ValueError):
            resolve_inference_settings("qwen3.6-35b-a3b", presence_penalty=3)


class EnableThinkingTests(unittest.TestCase):
    def test_enable_thinking_goes_in_the_chat_template_only_when_set(self):
        on = resolve_inference_settings("nemotron-3-super-120b-a12b", enable_thinking=True, temperature=1, top_p=0.95)
        self.assertEqual(on["extra_body"], {"chat_template_kwargs": {"enable_thinking": True}})
        self.assertIsNone(resolve_inference_settings("nemotron-3-super-120b-a12b", temperature=1)["extra_body"])
        off = resolve_inference_settings("qwen3.8-27b", enable_thinking=False)
        self.assertFalse(off["extra_body"]["chat_template_kwargs"]["enable_thinking"])

    def test_enable_thinking_is_not_for_glm_or_with_thinking(self):
        with self.assertRaises(ValueError):
            resolve_inference_settings("glm-5.3", enable_thinking=True)
        with self.assertRaises(ValueError):
            resolve_inference_settings("nemotron-3-super-120b-a12b", enable_thinking=True, thinking="enabled")


if __name__ == "__main__":
    unittest.main()
