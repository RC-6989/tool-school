"""Synthetic provider envelopes. No credentials or provider SDKs."""
import unittest

from tool_school.providers import extract


def chat(args='{"city":"Lyon"}'):
    return {"type": "function", "function": {"name": "forecast", "arguments": args}}


def completion(message, finish):
    return {"object": "chat.completion", "choices": [
        {"index": 0, "message": message, "finish_reason": finish}
    ]}


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.message = {"role": "assistant", "content": None, "tool_calls": [chat()]}
        self.function = {"type": "function_call", "name": "forecast", "arguments": '{"city":"Lyon"}'}
        self.block = {"type": "tool_use", "name": "forecast", "input": {"city": "Lyon"}}
        self.expected = [{"name": "forecast", "arguments": {"city": "Lyon"}}]

    def reject(self, *responses):
        for response in responses:
            with self.subTest(response=response), self.assertRaises(ValueError) as caught:
                extract(response)
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertLess(len(str(caught.exception)), 80)

    def test_order_and_equivalence(self):
        self.assertEqual(extract(self.message), self.expected)
        self.assertEqual(extract(completion(self.message, "tool_calls")), self.expected)
        second = {"name": "clock", "arguments": {}}
        self.message["tool_calls"].append({"type": "function", "function": dict(second, arguments="{}")})
        self.assertEqual(extract(self.message), self.expected + [second])
        responses = {"status": "completed", "output": [
            {"type": "reasoning", "summary": []}, self.function,
            dict(second, type="function_call", arguments="{}", status="completed")
        ]}
        self.assertEqual(extract(responses), self.expected + [second])
        anthropic = {"type": "message", "role": "assistant", "stop_reason": "tool_use",
                     "content": [{"type": "text", "text": "Checking"}, self.block,
                                 {"type": "tool_use", "name": "clock", "input": {}}]}
        self.assertEqual(extract(anthropic), self.expected + [second])

    def test_text_is_never_dispatched(self):
        answer = {"role": "assistant", "content": '{"tool":"exec","arguments":{}}'}
        for response in (
            answer, completion(answer, "stop"),
            {"role": "assistant", "content": None, "refusal": "No"},
            {"output": [{"type": "message", "role": "assistant",
                         "content": [{"type": "output_text", "text": "Hello"}]}]},
            {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Hello"}]},
        ):
            self.assertEqual(extract(response), [])

    def test_strict_arguments(self):
        for raw in ('{"PRIVATE":1,"PRIVATE":2}', '[]', 'null', '{"x":NaN}', '{"x":1e400}',
                    '{"x":', '{} trailing', {}, None):
            self.reject({"tool_calls": [chat(raw)]}, {"output": [dict(self.function, arguments=raw)]})
        for value in ('{}', None, [], {"PRIVATE": float("inf")}):
            self.reject({"content": [dict(self.block, input=value)]})

    def test_incomplete_ambiguous_or_unsupported(self):
        choices = completion(self.message, "tool_calls")["choices"]
        self.reject(
            None, {}, [], {"choices": []}, {"choices": choices * 2},
            {"choices": choices, "output": [self.function]}, {"choices": [{"delta": self.message}]},
            completion(self.message, "length"), completion(self.message, "stop"),
            completion(self.message, None), {"output": [self.function], "status": "incomplete"},
            {"output": [dict(self.function, status="in_progress")]},
            {"content": [self.block], "stop_reason": "max_tokens"},
            {"content": [self.block], "stop_reason": "end_turn"},
            {"content": [self.block, {"type": "server_tool_use"}]},
            {"output": [self.function, {"type": "web_search_call"}]},
            {"tool_calls": [chat(), {"type": "custom"}]},
            {"role": "assistant", "content": "text", "function_call": {"name": "PRIVATE"}},
            {"role": "user", "content": "text"}, {"output": []}, {"content": []},
            {"output": [{"type": "message", "content": [{"type": []}]}]},
            {"output": [dict(self.function, name=" ")]}, {"tool_calls": [None]},
            {"content": [self.block], "error": "PRIVATE"}, {"type": "PRIVATE", "content": [self.block]},
        )
