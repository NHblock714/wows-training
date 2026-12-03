"""Exercise the desktop room through the deployable central relay over loopback."""
import asyncio
from concurrent.futures import Future
import os
from threading import Thread
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from wows_training.desktop.tactical_room_controller import TacticalRoomController
from wows_training.tactical_board_document import TacticalBoardDocument
from wows_training.tactical_relay_server import TacticalRelay, start_server


class TacticalCentralRoomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        self.doCleanups()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def relay(self):
        started = Future()

        async def serve():
            async with await start_server(TacticalRelay(), "127.0.0.1", 0, allow_plain_transport=True) as server:
                stop = asyncio.Event()
                started.set_result((asyncio.get_running_loop(), stop, server.sockets[0].getsockname()[1]))
                await stop.wait()

        def run():
            try:
                asyncio.run(serve())
            except Exception as exc:
                if not started.done():
                    started.set_exception(exc)
                else:
                    raise

        thread = Thread(target=run, daemon=True)
        thread.start()
        loop, stop, port = started.result(5)

        def shut_down():
            if thread.is_alive():
                loop.call_soon_threadsafe(stop.set)
                thread.join(7)
                self.assertFalse(thread.is_alive())

        self.addCleanup(shut_down)
        return f"ws://127.0.0.1:{port}/", shut_down

    def room(self):
        room = TacticalRoomController()
        self.addCleanup(room.leave)
        return room

    def wait_for(self, check):
        end = time.monotonic() + 5
        while not check() and time.monotonic() < end:
            QTest.qWait(10)
        self.assertTrue(check())

    def test_two_guests_join_by_room_number_or_invite_and_sync(self):
        endpoint, _ = self.relay()
        document = TacticalBoardDocument("40_Okinawa", "15.10.0.13533378")
        ship = document.add_ship(.2, .3, "CA", "马赛")
        host, editor, viewer, denied = (self.room() for _ in range(4))
        self.assertTrue(host.start_host(document.snapshot(), "房主", "房间密码", relay_url=endpoint))
        self.assertTrue(host.busy)
        self.assertEqual(host.invite, "")
        self.wait_for(lambda: host.connected)
        self.assertEqual(host.network, "relay")
        self.assertEqual(len(host.room_code), 20)
        self.assertTrue(host.invite.startswith("wows-relay+ws://"))

        notices = []
        denied.notice.connect(notices.append)
        self.assertTrue(denied.join(host.invite, "路人", "错误密码"))
        self.wait_for(lambda: denied.mode == "idle" and bool(notices))
        self.assertIn("密码", notices[-1])

        received = []
        viewer.board_received.connect(received.append)
        self.assertTrue(editor.join(host.room_code, "编辑", "房间密码", relay_url=endpoint))
        self.assertTrue(viewer.join(host.invite, "旁观", "房间密码"))
        self.wait_for(lambda: editor.connected and viewer.connected and received)
        self.assertEqual(received[-1], document.snapshot())
        self.assertFalse(viewer.can_edit)
        member = next(m["id"] for m in host.members if m["name"] == "编辑")
        self.assertTrue(host.set_role(member, "editor"))
        self.wait_for(lambda: editor.can_edit)
        host_pings, editor_pings, viewer_pings = [], [], []
        for room, pings in ((host, host_pings), (editor, editor_pings), (viewer, viewer_pings)):
            room.ping_received.connect(pings.append)
        self.assertFalse(viewer.publish_ping(.8, .3))
        self.assertTrue(host.publish_ping(.5, .6))
        self.wait_for(lambda: editor_pings == viewer_pings == [{"u": .5, "v": .6}])
        self.assertTrue(editor.publish_ping(.3, .2))
        self.wait_for(lambda: host_pings == [{"u": .3, "v": .2}] and len(viewer_pings) == 2)
        self.assertEqual(viewer_pings[1], host_pings[0])
        self.assertEqual(len(editor_pings), 1)
        self.assertEqual(host.revision, 0)

        host_chat, viewer_chat, late_history = [], [], []
        host.chat_received.connect(host_chat.append)
        viewer.chat_received.connect(viewer_chat.append)
        denied.chat_history_received.connect(late_history.append)
        self.assertTrue(viewer.chat_available)
        self.assertFalse(viewer.send_chat(' ' * 301))
        self.assertTrue(viewer.send_chat('请看 C 点外侧 <确认>'))
        self.wait_for(lambda: len(host_chat) == len(viewer_chat) == 1)
        self.assertEqual(viewer_chat, host_chat)
        self.assertEqual(host_chat[0]['name'], '旁观')
        self.assertEqual(host_chat[0]['role'], 'viewer')
        self.assertEqual(host_chat[0]['text'], '请看 C 点外侧 <确认>')
        self.assertTrue(host.send_chat('收到'))
        self.wait_for(lambda: viewer_chat == host_chat and len(host_chat) == 2)
        self.assertTrue(denied.join(host.invite, '新队员', '房间密码'))
        self.wait_for(lambda: denied.connected and late_history == [host_chat])
        self.assertEqual(host.revision, 0)

        document.update(ship, name="调整后的马赛", scale=1.4, outline='white')
        document.add_text(.6, .8, "第一交战区")
        document.add_box(.7, .55, heading=15, line_style='dashed')
        document.add_stroke([(.26, .44), (.36, .53), (.47, .42)], line_style='dashed', line_width=4.5)
        self.assertTrue(editor.submit_local(document.snapshot()))
        self.wait_for(lambda: host.revision == editor.revision == viewer.revision == 1)
        self.assertEqual(received[-1], document.snapshot())

        host.leave()
        self.wait_for(lambda: editor.mode == viewer.mode == denied.mode == "idle")

    def test_room_closes_if_central_service_stops(self):
        endpoint, shutdown = self.relay()
        doc = TacticalBoardDocument("40_Okinawa", "15.10.0.13533378")
        host = self.room()
        notices = []
        host.notice.connect(notices.append)
        self.assertTrue(host.start_host(doc.snapshot(), "房主", "房间密码", relay_url=endpoint))
        self.wait_for(lambda: host.connected)
        shutdown()
        self.wait_for(lambda: host.mode == "idle" and bool(notices))
        self.assertEqual(host.invite, "")


if __name__ == "__main__":
    unittest.main()
