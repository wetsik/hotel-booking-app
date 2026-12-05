import asyncio
from collections.abc import Awaitable, Callable


class BoundedNotificationProcessor:

    def __init__(self, workers=3, queue_limit=10):
        if workers < 1 or queue_limit < 1:
            raise ValueError("Limits must be positive")

        self.queue = asyncio.Queue(maxsize=queue_limit)
        self.worker_count = workers
        self.tasks = []
        self.closed = False

        self.accepted = 0
        self.rejected = 0
        self.completed = 0
        self.cancelled = 0
        self.failed = 0
        self.active = 0
        self.peak_active = 0
        self.peak_queue = 0

    async def start(self):
        if self.closed or self.tasks:
            raise RuntimeError("Processor cannot be started")

        self.tasks = [
            asyncio.create_task(self._worker())
            for _ in range(self.worker_count)
        ]

    def submit(self, job: Callable[[], Awaitable[None]]) -> str:
        if self.closed or not self.tasks or self.queue.full():
            self.rejected += 1
            return "Retry"

        self.queue.put_nowait(job)
        self.accepted += 1
        self.peak_queue = max(
            self.peak_queue, self.queue.qsize()
        )
        return "Accepted"

    async def _worker(self):
        while True:
            job = await self.queue.get()
            self.active += 1
            self.peak_active = max(
                self.peak_active, self.active
            )

            try:
                await job()
                self.completed += 1
            except asyncio.CancelledError:
                self.cancelled += 1
                raise
            except Exception:
                self.failed += 1
            finally:
                self.active -= 1
                self.queue.task_done()

    async def shutdown(self, cancel=False):
        self.closed = True

        if not cancel:
            await self.queue.join()

        for task in self.tasks:
            task.cancel()

        await asyncio.gather(
            *self.tasks, return_exceptions=True
        )

        while not self.queue.empty():
            self.queue.get_nowait()
            self.cancelled += 1
            self.queue.task_done()

        self.tasks.clear()

    def stats(self):
        return {
            "accepted": self.accepted,
            "rejected": self.rejected,
            "completed": self.completed,
            "cancelled": self.cancelled,
            "failed": self.failed,
            "active": self.active,
            "pending": self.queue.qsize(),
            "peak_active": self.peak_active,
            "peak_queue": self.peak_queue,
        }
