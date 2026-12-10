import unittest
from unittest.mock import patch

from deploy.softphone_hook import send_event


class SoftphoneHookTests(unittest.TestCase):
    @patch("deploy.softphone_hook.send_via_ws")
    @patch("deploy.softphone_hook.send_via_udp")
    @patch("deploy.softphone_hook.os.name", "nt")
    def test_windows_hook_forwards_microsip_caller_id(self, send_udp, _send_ws):
        send_event("incoming", "+15551234567")

        payload = send_udp.call_args.args[0]
        self.assertEqual(payload["softphone"], "microsip")
        self.assertEqual(payload["caller_id"], "+15551234567")


if __name__ == "__main__":
    unittest.main()
