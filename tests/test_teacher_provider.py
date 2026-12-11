"""Checks for routed teacher credentials and frozen model identity."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness_self_evo.backends import DeepSeek
from harness_self_evo.contracts import OFFICIAL_TEACHER, validate_teacher_reply


PROVIDER = {
    "api_base": "https://teacher.example.org/v1",
    "requested_model": "deepseek-flash-alias",
    "served_model": "deepseek-flash-snapshot",
}


class TeacherProviderTests(unittest.TestCase):
    def test_custom_route_uses_its_key_and_preserves_both_model_ids(self):
        def open_request(request, timeout):
            requests.append(request)
            if request.get_method() == "GET":
                return BytesIO(json.dumps({"data": [{"id": PROVIDER["requested_model"]}]}).encode())
            return BytesIO(json.dumps({
                "model": PROVIDER["served_model"],
                "usage": {"completion_tokens": 3},
                "choices": [{"message": {"content": '{"ok":true}', "reasoning_content": "private"}, "finish_reason": "stop"}],
            }).encode())

        requests = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = root / "credential"
            key.write_text("sk-example\n")
            with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "official-only"}), patch(
                "urllib.request.OpenerDirector.open", side_effect=open_request
            ):
                client = DeepSeek(root / "transport", provider=PROVIDER, credential_file=key)
                result = client("test", {"messages": [], "max_tokens": 8})
            self.assertEqual([r.full_url for r in requests], [
                PROVIDER["api_base"] + "/models", PROVIDER["api_base"] + "/chat/completions",
            ])
            self.assertTrue(all(r.get_header("Authorization") == "Bearer sk-example" for r in requests))
            self.assertEqual(json.loads(requests[1].data)["model"], PROVIDER["requested_model"])
            validate_teacher_reply(result, {"teacher_provider": PROVIDER})
            trace = (root / "transport/call-0001.json").read_text()
            self.assertNotIn("sk-example", trace)
            self.assertNotIn("reasoning_content", trace)

    def test_frozen_profile_rejects_wrong_route_and_legacy_identity_still_works(self):
        changed = dict(PROVIDER, api_base=OFFICIAL_TEACHER["api_base"])
        with self.assertRaisesRegex(ValueError, "drift"):
            validate_teacher_reply(changed, {"teacher_provider": PROVIDER})
        validate_teacher_reply({"served_model": OFFICIAL_TEACHER["served_model"]}, {})
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "provider-specific"):
                DeepSeek(tmp, provider=PROVIDER)


if __name__ == "__main__":
    unittest.main()
