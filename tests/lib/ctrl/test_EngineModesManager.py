from unittest import TestCase
from unittest.mock import MagicMock, patch

from castervoice.lib.ctrl.mgr.engine_manager import EngineModesManager


class mockExclusiveManager():
    def __init__(self, on_set_mode=None):
        self.calls = []
        self._on_set_mode = on_set_mode

    def set_mode(self, mode, modetype):
        self.calls.append((mode, modetype))
        if self._on_set_mode is not None:
            self._on_set_mode(mode, modetype)


class TestEngineModesManager(TestCase):
    def setUp(self):
        self._manager = EngineModesManager(mockExclusiveManager())

    def test_set_engine_mode(self):
        self._manager.set_engine_mode(mode="numbers", state=True)
        self.assertEqual("numbers", self._manager.get_engine_mode())

    def test_get_previous_engine_state(self):
        self._manager.set_engine_mode(mode="spell", state=True)
        self._manager.set_engine_mode(mode="dictation", state=True)
        self.assertEqual("spell", self._manager.previous_engine_state)

    def test_restore_previous_engine_mode(self):
        self._manager.set_engine_mode(mode="spell", state=True)
        self._manager.set_engine_mode(mode="dictation", state=True)
        self._manager.set_engine_mode(state=False)
        self.assertEqual("spell", self._manager.get_engine_mode())

    def test_fail_engine_mode_change(self):
        self._manager.set_engine_mode(mode="numbers", state=True)
        self._manager.set_engine_mode(state=True)
        self.assertEqual("numbers", self._manager.get_engine_mode())

    def test_fail_invalid_mode(self):
        self._manager.set_engine_mode(mode="invalid", state=True)
        self.assertNotEqual("invalid", self._manager.get_engine_mode())

    def test_set_mic_mode(self):
        self._manager.set_mic_mode(mode="sleeping")
        self.assertEqual("sleeping", self._manager.get_mic_mode())

    def test_add_and_trigger_mic_listener(self):
        events = []

        def listener(mode):
            events.append(mode)

        self._manager.add_mic_listener(listener)
        self._manager.set_mic_mode("sleeping")
        self._manager.set_mic_mode("on")
        self._manager.set_mic_mode("on")
        self.assertEqual(["sleeping", "on", "on"], events)

    def test_remove_mic_listener(self):
        events = []

        def listener(mode):
            events.append(mode)

        self._manager.add_mic_listener(listener)
        self._manager.set_mic_mode("sleeping")
        self._manager.remove_mic_listener(listener)
        self._manager.remove_mic_listener(listener)
        self._manager.set_mic_mode("on")
        self.assertEqual(["sleeping"], events)

    def test_duplicate_mic_listener_registration(self):
        events = []

        def listener(mode):
            events.append(mode)

        self._manager.add_mic_listener(listener)
        self._manager.add_mic_listener(listener)
        self._manager.set_mic_mode("sleeping")
        self.assertEqual(["sleeping"], events)

    def test_add_non_callable_mic_listener_raises(self):
        with self.assertRaises(TypeError):
            self._manager.add_mic_listener(None)
        with self.assertRaises(TypeError):
            self._manager.add_mic_listener("not_callable")

    def test_invalid_mic_mode_does_not_notify_listeners(self):
        events = []
        self._manager.add_mic_listener(events.append)

        self._manager.set_mic_mode("invalid")
        self._manager.set_mic_mode("off")
        self.assertEqual([], events)

    def test_broken_mic_listener_isolated(self):
        def broken_listener(mode):
            raise RuntimeError("listener failure")

        events = []

        def good_listener(mode):
            events.append(mode)

        self._manager.add_mic_listener(broken_listener)
        self._manager.add_mic_listener(good_listener)
        # Should not raise exception
        self._manager.set_mic_mode("sleeping")
        self.assertEqual("sleeping", self._manager.get_mic_mode())
        self.assertEqual(["sleeping"], events)

    def test_mic_listener_self_removal_during_notification(self):
        events = []

        def one_shot(mode):
            events.append(("one_shot", mode))
            self._manager.remove_mic_listener(one_shot)

        def persistent(mode):
            events.append(("persistent", mode))

        self._manager.add_mic_listener(one_shot)
        self._manager.add_mic_listener(persistent)

        self._manager.set_mic_mode("sleeping")
        self._manager.set_mic_mode("on")
        self.assertEqual(
            [("one_shot", "sleeping"), ("persistent", "sleeping"), ("persistent", "on")],
            events,
        )

    def test_mic_listeners_notified_after_exclusivity_update(self):
        call_order = []
        exclusive = mockExclusiveManager(
            on_set_mode=lambda mode, modetype: call_order.append(("exclusive", mode))
        )
        manager = EngineModesManager(exclusive)
        manager.add_mic_listener(lambda mode: call_order.append(("listener", mode)))

        manager.set_mic_mode("sleeping")
        self.assertEqual([("exclusive", "sleeping"), ("listener", "sleeping")], call_order)

    def test_natlink_set_mic_mode_order_and_off_mode(self):
        call_order = []
        fake_engine = MagicMock()
        fake_engine.name = "natlink"
        fake_natlink = MagicMock()
        fake_natlink.setMicState.side_effect = lambda mode: call_order.append(("natlink", mode))
        exclusive = mockExclusiveManager(
            on_set_mode=lambda mode, modetype: call_order.append(("exclusive", mode))
        )

        with patch("castervoice.lib.ctrl.mgr.engine_manager.get_current_engine", return_value=fake_engine), \
                patch("castervoice.lib.ctrl.mgr.engine_manager.natlink", fake_natlink):
            manager = EngineModesManager(exclusive)
            manager.add_mic_listener(lambda mode: call_order.append(("listener", mode)))
            manager.set_mic_mode("off")

        self.assertEqual(
            [("natlink", "off"), ("exclusive", "off"), ("listener", "off")],
            call_order,
        )

    def test_natlink_sync_mode_notifies_initial_and_external_changes(self):
        events = []
        fake_engine = MagicMock()
        fake_engine.name = "natlink"
        fake_natlink = MagicMock()
        fake_natlink.getMicState.side_effect = ["on", "on", "sleeping"]

        with patch("castervoice.lib.ctrl.mgr.engine_manager.get_current_engine", return_value=fake_engine), \
                patch("castervoice.lib.ctrl.mgr.engine_manager.natlink", fake_natlink):
            manager = EngineModesManager(mockExclusiveManager())
            manager.add_mic_listener(events.append)

            # Initial sync discovers Dragon state without calling setMicState
            manager._sync_mode()
            self.assertEqual("on", manager.get_mic_mode())
            self.assertEqual(["on"], events)
            fake_natlink.setMicState.assert_not_called()

            # Unchanged poll does not re-notify
            manager._sync_mode()
            self.assertEqual(["on"], events)

            # External DragonBar change routes through set_mic_mode and notifies
            manager._sync_mode()
            self.assertEqual("sleeping", manager.get_mic_mode())
            self.assertEqual(["on", "sleeping"], events)
            fake_natlink.setMicState.assert_called_once_with("sleeping")

    def test_natlink_sync_mode_ignores_disabled_initial_state(self):
        events = []
        fake_engine = MagicMock()
        fake_engine.name = "natlink"
        fake_natlink = MagicMock()
        fake_natlink.getMicState.side_effect = ["disabled", "on"]

        with patch("castervoice.lib.ctrl.mgr.engine_manager.get_current_engine", return_value=fake_engine), \
                patch("castervoice.lib.ctrl.mgr.engine_manager.natlink", fake_natlink):
            manager = EngineModesManager(mockExclusiveManager())
            manager.add_mic_listener(events.append)

            manager._sync_mode()
            self.assertEqual("disabled", manager.get_mic_mode())
            self.assertEqual([], events)

            manager._sync_mode()
            self.assertEqual("on", manager.get_mic_mode())
            self.assertEqual(["on"], events)
