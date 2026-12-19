"""unregister-worker：按注册名收回 Worker，收回后不再派发。

验收从框架管理器与调度器的公开行为观察：是否继续执行、销毁是否发生、
重名与收回未启用名字是否失败。不断言调度名单的内部存放方式。
"""

import threading
import time

import pytest

from zoo_framework.constant import WaiterConstant
from zoo_framework.core import Master
from zoo_framework.core.waiter.base_waiter import BaseWaiter
from zoo_framework.workers import BaseWorker


def _wait_until(predicate, timeout: float = 5.0, interval: float = 0.005) -> bool:
    """等待条件成立；超时返回最后一次判定结果。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class _LoopWorker(BaseWorker):
    """循环执行并记录次数与销毁次数的 Worker。"""

    def __init__(self, name: str):
        super().__init__(
            {
                "name": name,
                "is_loop": True,
                "delay_time": 0,
                "sleep_func": lambda _seconds: None,
            }
        )
        self.runs = 0
        self.destroyed = 0

    def _execute(self):
        self.runs += 1
        return self.runs

    def _destroy(self, result):
        self.destroyed += 1


class _BlockingWorker(_LoopWorker):
    """第一次执行阻塞到测试释放，用来固定「正在执行」这一条件。"""

    def __init__(self, name: str):
        super().__init__(name)
        self.started = threading.Event()
        self.release = threading.Event()

    def _execute(self):
        self.runs += 1
        self.started.set()
        self.release.wait(10.0)
        return self.runs


def _make_waiter() -> BaseWaiter:
    """构造线程池调度器，避免依赖进程配置。"""
    return BaseWaiter(model_name=WaiterConstant.WORKER_MODE_THREAD_POOL, pool_size=4)


def _silence_default_workers(master: Master) -> None:
    """默认 Worker 一轮会睡数秒，线程模式停机不等待。测试只调度本用例的 Worker。"""
    for worker in list(master.waiter.core.workers):
        if getattr(worker, "registry_name", None) in {"EventWorker", "StateMachineWorker"}:
            master.waiter.remove_worker(worker)


class TestScheduleRemoval:
    """worker-scheduling：收回必须从调度中撤下，不能只删注册记录。"""

    def test_removed_worker_stops_and_the_other_keeps_running(self):
        """Scenario: 收回后不再执行；未收回的 Worker 继续执行。"""
        waiter = _make_waiter()
        kept = _LoopWorker("Kept")
        removed = _LoopWorker("Removed")
        waiter.call_workers([kept, removed])

        waiter.execute_service()
        assert _wait_until(lambda: kept.runs >= 1 and removed.runs >= 1)

        waiter.remove_worker(removed)
        removed_runs = removed.runs
        kept_runs = kept.runs

        for _ in range(3):
            waiter.execute_service()
            time.sleep(0.02)

        assert _wait_until(lambda: kept.runs > kept_runs), "未移除的 Worker 停止了执行"
        assert removed.runs == removed_runs, "已从调度移除的 Worker 仍被执行"
        waiter.shutdown()

    def test_dispatch_after_removal_does_not_start(self):
        """收回生效后，已经选中该 Worker 的这一轮也不能再开始执行。"""
        waiter = _make_waiter()
        worker = _LoopWorker("LateStart")
        waiter.call_workers([worker])

        waiter.remove_worker(worker)
        waiter._dispatch_worker(worker)
        time.sleep(0.05)

        assert worker.runs == 0, "已从调度移除的 Worker 仍被这一轮派发"
        waiter.shutdown()

    def test_registry_delete_alone_does_not_stop_dispatch(self):
        """只从注册表删除、仍留在调度中的 Worker，不能算已经收回。"""
        master = Master()
        _silence_default_workers(master)
        holder: dict = {}

        class Late(_LoopWorker):
            def __init__(self):
                super().__init__("OnlyRegistry")
                holder["worker"] = self

        master.register_worker("OnlyRegistry", Late)
        worker = holder["worker"]
        master.waiter.execute_service()
        assert _wait_until(lambda: worker.runs >= 1)

        master.worker_registry.unregister("OnlyRegistry")
        runs_after_registry_delete = worker.runs
        master.waiter.execute_service()
        assert _wait_until(lambda: worker.runs > runs_after_registry_delete), (
            "只删注册表后 Worker 已不再派发，无法证明调度名单才是派发依据"
        )

        master.waiter.remove_worker(worker)
        runs_after_schedule_remove = worker.runs
        for _ in range(3):
            master.waiter.execute_service()
            time.sleep(0.02)
        assert worker.runs == runs_after_schedule_remove, "调度器移除后仍被派发"
        master.shutdown()


class TestMasterRetract:
    """worker-lifecycle：管理器按注册名启用与收回。"""

    def test_duplicate_register_raises_and_keeps_original(self):
        """Scenario: 重复注册同名 Worker 被拒绝。"""
        master = Master()
        _silence_default_workers(master)
        created: list = []

        class First(_LoopWorker):
            def __init__(self):
                super().__init__("Dup")
                created.append(self)

        class Second(_LoopWorker):
            def __init__(self):
                super().__init__("Dup")
                created.append(self)

        master.register_worker("Dup", First)
        original = created[0]

        with pytest.raises(ValueError, match="Dup"):
            master.register_worker("Dup", Second)

        assert created == [original], "重复注册替换了已经启用的 Worker"
        assert master.worker_registry.get_worker("Dup") is original
        master.shutdown()

    def test_retract_idle_worker_destroys_and_stops(self):
        """Scenario: 按注册名收回空闲 Worker；收回后不再执行。"""
        master = Master()
        _silence_default_workers(master)
        holder: dict = {}

        class Idle(_LoopWorker):
            def __init__(self):
                super().__init__("IdleOne")
                holder["worker"] = self

        master.register_worker("IdleOne", Idle)
        worker = holder["worker"]
        master.waiter.execute_service()
        assert _wait_until(lambda: worker.runs >= 1), "启用后的 Worker 未被执行"
        assert _wait_until(lambda: not master.waiter.core.is_inflight(worker))

        master.unregister_worker("IdleOne")

        assert worker.destroyed == 1, "空闲收回没有执行销毁"
        runs = worker.runs
        for _ in range(3):
            master.waiter.execute_service()
            time.sleep(0.02)
        assert worker.runs == runs, "收回后 Worker 仍被派发"
        master.shutdown()

    def test_retract_unknown_name_raises(self):
        """Scenario: 收回并未启用的名字被拒绝。"""
        master = Master()
        _silence_default_workers(master)
        with pytest.raises(ValueError, match="Missing"):
            master.unregister_worker("Missing")
        master.shutdown()

    def test_retract_while_running_destroys_after_the_run(self):
        """Scenario: 正在执行时收回，等到这一次结束再销毁。"""
        master = Master()
        _silence_default_workers(master)
        holder: dict = {}

        class Busy(_BlockingWorker):
            def __init__(self):
                super().__init__("Busy")
                holder["worker"] = self

        master.register_worker("Busy", Busy)
        worker = holder["worker"]
        master.waiter.execute_service()
        assert worker.started.wait(5.0), "Worker 没有进入执行"

        master.unregister_worker("Busy")
        assert worker.destroyed == 0, "当前这一次尚未结束就销毁了"

        with pytest.raises(ValueError, match="Busy"):
            master.register_worker("Busy", Busy)

        worker.release.set()
        assert _wait_until(lambda: worker.destroyed == 1), "这一次结束后没有销毁"

        runs = worker.runs
        for _ in range(3):
            master.waiter.execute_service()
            time.sleep(0.02)
        assert worker.runs == runs, "收回后的执行结束后又开始了新的执行"
        master.shutdown()

    def test_retract_after_timeout_waits_until_the_run_ends(self):
        """超时只停止后续派发，收回仍须等这一次自己结束再销毁。"""
        master = Master()
        _silence_default_workers(master)
        holder: dict = {}

        class Hung(_BlockingWorker):
            def __init__(self):
                super().__init__("Hung")
                self._props["run_timeout"] = 0.05
                holder["worker"] = self

        master.register_worker("Hung", Hung)
        worker = holder["worker"]
        master.waiter.execute_service()
        assert worker.started.wait(5.0), "Worker 没有进入执行"

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not master.waiter.core.is_broken(worker):
            master.waiter.execute_service()
            time.sleep(0.01)
        assert master.waiter.core.is_broken(worker), "声明超时的 Worker 未被熔断"
        assert not master.waiter.core.is_inflight(worker), (
            "熔断后在飞记录仍在，无法证明收回不能只看在飞表"
        )
        assert not worker.release.is_set()

        master.unregister_worker("Hung")
        assert worker.destroyed == 0, "超时后、这一次尚未结束就销毁了"

        with pytest.raises(ValueError, match="Hung"):
            master.register_worker("Hung", Hung)

        worker.release.set()
        assert _wait_until(lambda: worker.destroyed == 1), "这一次结束后没有销毁"
        master.shutdown()

    def test_retract_during_failed_dispatch_still_destroys(self):
        """派发失败时这一次没有开始执行，收回仍须完成销毁。"""
        master = Master()
        _silence_default_workers(master)
        holder: dict = {}

        class Rejected(_LoopWorker):
            def __init__(self):
                super().__init__("Rejected")
                holder["worker"] = self

        master.register_worker("Rejected", Rejected)
        worker = holder["worker"]

        def fail_after_retract(core, dispatched):
            master.unregister_worker("Rejected")
            raise RuntimeError("dispatch failed")

        original_submit = master.waiter.model.submit

        def fail_only_rejected(core, dispatched):
            if dispatched is worker:
                fail_after_retract(core, dispatched)
            return original_submit(core, dispatched)

        master.waiter.model.submit = fail_only_rejected
        master.waiter.execute_service()

        assert worker.runs == 0, "派发失败的 Worker 不应开始执行"
        assert master.waiter.core.is_inflight(worker) is False
        assert worker.destroyed == 1, "派发失败后收回没有完成销毁"
        master.shutdown()

    def test_name_can_be_registered_again_after_retract(self):
        """Scenario: 收回完成后同一注册名可以再次启用。"""
        master = Master()
        _silence_default_workers(master)
        holder: dict = {}

        class Again(_LoopWorker):
            def __init__(self):
                super().__init__("Again")
                holder["worker"] = self

        master.register_worker("Again", Again)
        first = holder["worker"]
        master.waiter.execute_service()
        assert _wait_until(lambda: first.runs >= 1)
        assert _wait_until(lambda: not master.waiter.core.is_inflight(first))
        master.unregister_worker("Again")

        master.register_worker("Again", Again)
        second = holder["worker"]
        assert second is not first
        master.waiter.execute_service()
        assert _wait_until(lambda: second.runs >= 1), "再次启用后的 Worker 未被执行"
        master.shutdown()

    def test_retract_removes_health_entry(self):
        """收回完成后，健康登记不再包含该 Worker。"""
        master = Master()
        _silence_default_workers(master)

        class Healthy(_LoopWorker):
            def __init__(self):
                super().__init__("Healthy")

        master.register_worker("Healthy", Healthy)
        assert "Healthy" in master.get_health_report()

        worker = master.worker_registry.get_worker("Healthy")
        master.waiter.execute_service()
        assert _wait_until(lambda: worker.runs >= 1)
        assert _wait_until(lambda: not master.waiter.core.is_inflight(worker))

        master.unregister_worker("Healthy")
        assert "Healthy" not in master.get_health_report()
        master.shutdown()

    def test_shutdown_destroys_unretracted_worker_once(self):
        """Scenario: 未收回的 Worker 在停机时仍被销毁；已收回的不再销毁一次。"""
        master = Master()
        _silence_default_workers(master)
        holder: dict = {}

        class Stay(_LoopWorker):
            def __init__(self):
                super().__init__("Stay")
                holder["stay"] = self

        class Gone(_LoopWorker):
            def __init__(self):
                super().__init__("Gone")
                holder["gone"] = self

        master.register_worker("Stay", Stay)
        master.register_worker("Gone", Gone)
        stay = holder["stay"]
        gone = holder["gone"]
        master.waiter.execute_service()
        assert _wait_until(lambda: stay.runs >= 1 and gone.runs >= 1)
        assert _wait_until(
            lambda: (
                not master.waiter.core.is_inflight(stay)
                and not master.waiter.core.is_inflight(gone)
            )
        )

        master.unregister_worker("Gone")
        assert gone.destroyed == 1

        master.shutdown()
        assert stay.destroyed == 1, "未收回的 Worker 在停机时没有被销毁"
        assert gone.destroyed == 1, "已收回的 Worker 在停机时又被销毁了一次"
