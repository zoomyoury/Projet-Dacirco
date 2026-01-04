"""Momentum Based Algorithm.

This algorithm uses a "traffic heat" score (Momentum) to decide whether to keep
idle workers alive or kill them.
"""

import logging
from datetime import datetime
from uuid import UUID

from dacirco.enums import TCWorkerStatus
from dacirco.dataclasses import (
    PodParameters,
    SchedulerParameters,
    TCRequest,
    TCWorker,
    VMParameters,
)

_logger = logging.getLogger("dacirco.momentum_scheduler")


class MomentumBasedScheduler:
    """
    Scheduling algorithm based on Traffic Momentum.
    """

    def __init__(
        self,
        sched_params: SchedulerParameters,
        pod_params: dict[str, PodParameters],
        vm_params: dict[str, VMParameters],
    ) -> None:
        self._sched_params = sched_params
        self._pod_params = pod_params
        self._vm_params = vm_params
        
        # --- PARAMETRES MOMENTUM ---
        self._momentum = 0          # Score actuel (0 à 100)
        self._boost = 15            # Gain de momentum par nouvelle requête
        self._decay = 5             # Perte de momentum par cycle périodique
        self._threshold = 40        # Seuil: en dessous, on tue les workers inactifs

    def new_request(
        self,
        new_request_id: UUID,
        waiting_requests: list[TCRequest],
        active_requests: list[TCRequest],
        running_workers: list[TCWorker],
    ) -> tuple[list[str], list[tuple[UUID, UUID]]]:
        """
        Handles a new request. Boosts momentum and scales up if needed.
        """
        self._momentum = min(100, self._momentum + self._boost)
        _logger.debug(f"Momentum UP: {self._momentum}")

        new_workers: list[str] = []
        request_worker_pairs: list[tuple[UUID, UUID]] = []

        idle_workers = [w for w in running_workers if w.status == TCWorkerStatus.idle]

        pending = waiting_requests[:]
        while pending and idle_workers:
            req = pending.pop(0)
            worker = idle_workers.pop(0)
            request_worker_pairs.append((worker.worker_id, req.request_id))

        booting_workers_count = len([w for w in running_workers if w.status == TCWorkerStatus.booting])
        needed_workers = len(pending) - booting_workers_count

        if needed_workers > 0:
            for _ in range(needed_workers):
                new_workers.append("default")

        return new_workers, request_worker_pairs

    def worker_available(
        self,
        worker_id: UUID,
        waiting_requests: list[TCRequest],
        active_requests: list[TCRequest],
        running_workers: list[TCWorker],
    ) -> tuple[list[UUID], list[tuple[UUID, UUID]]]:
        """
        Worker finished a job. 
        """
        workers_to_delete: list[UUID] = []
        request_worker_pairs: list[tuple[UUID, UUID]] = []

        if waiting_requests:
            next_req = waiting_requests[0]
            request_worker_pairs.append((worker_id, next_req.request_id))
            return workers_to_delete, request_worker_pairs

        if self._momentum >= self._threshold:
            _logger.debug(f"Keeping worker {worker_id} idle (Momentum {self._momentum} >= {self._threshold})")
        else:
            _logger.debug(f"Killing worker {worker_id} (Momentum {self._momentum} < {self._threshold})")
            workers_to_delete.append(worker_id)

        return workers_to_delete, request_worker_pairs

    def periodic_update(
        self,
        waiting_requests: list[TCRequest],
        active_requests: list[TCRequest],
        running_workers: list[TCWorker],
        time_now: datetime | None = None,
    ) -> tuple[list[str], list[UUID], list[tuple[UUID, UUID]]]:
        """
        Decays momentum and cleans up idle workers.
        """
        if time_now is None:
            time_now = datetime.utcnow()

        new_workers: list[str] = []
        workers_to_delete: list[UUID] = []
        request_worker_pairs: list[tuple[UUID, UUID]] = []

        self._momentum = max(0, self._momentum - self._decay)

        idle_workers = [w for w in running_workers if w.status == TCWorkerStatus.idle]

        pending = waiting_requests[:]
        assigned_worker_ids = set()
        while pending and idle_workers:
            req = pending.pop(0)
            worker = idle_workers.pop(0)
            request_worker_pairs.append((worker.worker_id, req.request_id))
            assigned_worker_ids.add(worker.worker_id)

        booting_workers_count = len([w for w in running_workers if w.status == TCWorkerStatus.booting])
        needed_workers = len(pending) - booting_workers_count
        if needed_workers > 0:
            for _ in range(needed_workers):
                new_workers.append("default")

        remaining_idle = [w for w in idle_workers if w.worker_id not in assigned_worker_ids]
        if self._momentum < self._threshold:
            for w in remaining_idle:
                workers_to_delete.append(w.worker_id)

        return new_workers, workers_to_delete, request_worker_pairs
