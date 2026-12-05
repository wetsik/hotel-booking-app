import asyncio
import unittest

from hotel_booking.notifications.async_processor import (
    BoundedNotificationProcessor,
)


class P10Tests(unittest.IsolatedAsyncioTestCase):

    async def test_unbounded_workload(self):
        active = 0
        peak = 0

        async def notification():
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1

        await asyncio.gather(
            *(notification() for _ in range(30))
        )

        self.assertEqual(30, peak)
        print("\nUnbounded peak active:", peak)

    async def test_bounded_overload(self):
        processor = BoundedNotificationProcessor(3, 10)
        await processor.start()

        gate = asyncio.Event()

        async def notification():
            await gate.wait()

        try:
            for _ in range(3):
                processor.submit(notification)

            await asyncio.sleep(0)

            for _ in range(27):
                processor.submit(notification)

            self.assertEqual(13, processor.accepted)
            self.assertEqual(17, processor.rejected)
            self.assertEqual(10, processor.queue.qsize())
            self.assertEqual(3, processor.active)

            gate.set()
            await processor.shutdown()

            self.assertEqual(13, processor.completed)
            self.assertEqual(0, processor.active)
            self.assertEqual(0, processor.queue.qsize())
            self.assertLessEqual(processor.peak_active, 3)
            self.assertLessEqual(processor.peak_queue, 10)

            print("\nBounded overload:", processor.stats())
        finally:
            await processor.shutdown(cancel=True)

    async def test_cancellation_no_orphans(self):
        processor = BoundedNotificationProcessor(3, 10)
        await processor.start()

        gate = asyncio.Event()

        async def notification():
            await gate.wait()

        for _ in range(3):
            processor.submit(notification)

        await asyncio.sleep(0)

        for _ in range(10):
            processor.submit(notification)

        workers = list(processor.tasks)
        await processor.shutdown(cancel=True)

        self.assertEqual(13, processor.cancelled)
        self.assertEqual(0, processor.active)
        self.assertEqual(0, processor.queue.qsize())
        self.assertTrue(all(task.done() for task in workers))
        self.assertEqual([], processor.tasks)

        print("\nCancellation:", processor.stats())

    async def test_failure_and_rejection(self):
        processor = BoundedNotificationProcessor(1, 2)
        await processor.start()

        async def broken():
            raise RuntimeError("Notification failed")

        async def successful():
            pass

        processor.submit(broken)
        processor.submit(successful)

        await processor.shutdown()

        self.assertEqual(1, processor.failed)
        self.assertEqual(1, processor.completed)
        self.assertEqual("Retry", processor.submit(successful))

        print("\nFailure handling:", processor.stats())


if __name__ == "__main__":
    unittest.main()
