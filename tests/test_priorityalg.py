import pytest
from datetime import datetime, timezone, timedelta
from random import choice
from uuid import uuid4
from collections.abc import Callable
# Assurez-vous d'importer votre classe d'algorithme
from dacirco.controller.priorityalg import PriorityBackfillingAlgorithm
from dacirco.dataclasses import (
    PodParameters,
    SchedulerParameters,
    TCWorker,
    VMParameters,
    TCRequest,
)
from dacirco.enums import AlgorithmName, RunnerType, TCRequestStatus, TCWorkerStatus


# --- FIXTURES ET PARAMÈTRES ---

# La fixture params est essentielle et doit être présente dans votre fichier de test.
# Nous laissons l'algorithme sur 'priorityalg' pour utiliser la bonne instanciation.
@pytest.fixture
def params() -> (
    tuple[SchedulerParameters, dict[str, PodParameters], dict[str, VMParameters]]
):
    """Génère les paramètres de base, incluant les profils pour les tests VCPU."""
    sched_params = SchedulerParameters(
        max_workers=9,
        call_interval=10,
        max_idle_time=20, 
        algorithm=AlgorithmName.priorityalg, 
        runner_type=RunnerType.vm,
        # ------------------------------------------------------------------
        # AJOUT DES ARGUMENTS MANQUANTS :
        concentrate_workers=True,
        spread_workers=False,
        # ------------------------------------------------------------------
    )
    # Définition des profils VM
    vm_params = {
        "ultrafast_profile": VMParameters(image="dacirco-worker", flavor="s10.medium", key="k", security_group="s", network="n"),
        "fast_profile": VMParameters(image="dacirco-worker", flavor="s10.small", key="k", security_group="s", network="n"),
    }
    return sched_params, {}, vm_params


@pytest.fixture
def priority_alg(
    params: tuple[
        SchedulerParameters, dict[str, PodParameters], dict[str, VMParameters]
    ],
) -> PriorityBackfillingAlgorithm:
    """Crée une instance de PriorityBackfillingAlgorithm (votre algo)."""
    return PriorityBackfillingAlgorithm(*params)


@pytest.fixture
def new_request() -> Callable[[int, TCRequestStatus], TCRequest]:
    """Factory pour créer des TCRequest, permettant de forcer la vitesse."""
    def _new_request(
        n: int, status: TCRequestStatus = TCRequestStatus.waiting, speed: str = None
    ) -> TCRequest:
        request_id = uuid4()
        final_speed = speed if speed else choice(["fast", "ultrafast"])
        t_received = datetime.fromisoformat(f"2024-10-01T00:{n:02}:00").replace(tzinfo=timezone.utc)
        request = TCRequest(
            request_id=request_id,
            input_video=f"input_{n}.mp4",
            output_video=f"output_{n}.mp4",
            t_received=t_received,
            bitrate=n,
            speed=final_speed,
            status=status,
        )
        return request
    return _new_request


@pytest.fixture
def new_worker() -> Callable[[int, TCWorkerStatus], TCWorker]:
    """Factory pour créer des TCWorker."""
    def _new_worker(n: int, status: TCWorkerStatus) -> TCWorker:
        worker_id = uuid4()
        worker = TCWorker(
            worker_id=worker_id,
            name=f"worker_{n}",
            param_key="default", 
            t_created=datetime.fromisoformat(f"2024-10-01T00:{n:02}:00").replace(tzinfo=timezone.utc),
            status=status,
        )
        return worker
    return _new_worker


# --------------------------------------------------------------------------------


## 🧠 Tests new_request (Admission)

def test_new_request_admit_ok(
    priority_alg: PriorityBackfillingAlgorithm,
    new_request: Callable[[int, TCRequestStatus], TCRequest],
    new_worker: Callable[[int, TCWorkerStatus], TCWorker],
):
    """Teste si un Worker est créé lorsque la capacité (Max Workers = 9) n'est pas atteinte."""
    
    # ARRANGE : 5 Workers en cours d'exécution (5 < 9)
    running_workers = [new_worker(n, TCWorkerStatus.busy) for n in range(5)]
    new_req = new_request(6, TCRequestStatus.waiting, speed="fast")
    waiting_requests = [new_req]
    
    # ACT
    new_workers, request_worker_pairs = priority_alg.new_request(
        new_req.request_id, waiting_requests, [], running_workers
    )
    
    # ASSERT
    # Attendu : Le Worker est lancé car 5 < 9
    # NOTE: L'algo renvoie le profil "default" selon votre code
    assert new_workers == ["default"], "Devrait créer le Worker car la capacité simplifiée n'est pas dépassée."


def test_new_request_admit_refused(
    priority_alg: PriorityBackfillingAlgorithm,
    new_request: Callable[[int, TCRequestStatus], TCRequest],
    new_worker: Callable[[int, TCWorkerStatus], TCWorker],
):
    """Teste si un Worker est refusé lorsque la capacité (Max Workers = 9) est atteinte."""
    
    # ARRANGE : 9 Workers en cours d'exécution (9 = 9)
    running_workers = [new_worker(n, TCWorkerStatus.busy) for n in range(9)]
    new_req = new_request(10, TCRequestStatus.waiting, speed="fast")
    waiting_requests = [new_req]
    
    # ACT
    new_workers, request_worker_pairs = priority_alg.new_request(
        new_req.request_id, waiting_requests, [], running_workers
    )
    
    # ASSERT
    # Attendu : Le Worker est refusé car 9 >= 9
    assert new_workers == [], "Le Worker devrait être refusé car la capacité max est atteinte."


# --------------------------------------------------------------------------------

## 🧠 Tests worker_available (Priorité et Backfilling)

def test_worker_available_priority_over_fifo(
    priority_alg: PriorityBackfillingAlgorithm,
    new_request: Callable[[int], TCRequest],
    new_worker: Callable[[int, TCWorkerStatus], TCWorker],
):
    """Teste si worker_available choisit la requête la plus prioritaire (ultrafast) avant la plus ancienne (fast)."""

    # ARRANGE
    worker = new_worker(1, TCWorkerStatus.idle)
    worker_id = worker.worker_id
    
    # Tâche A (la plus ancienne) : Fast (Priorité 1)
    req_A = new_request(1, TCRequestStatus.waiting, speed="fast")
    req_A.t_received = datetime.fromisoformat("2024-10-01T00:01:00").replace(tzinfo=timezone.utc)
    
    # Tâche B (la plus récente) : Ultrafast (Priorité 0)
    req_B = new_request(2, TCRequestStatus.waiting, speed="ultrafast")
    req_B.t_received = datetime.fromisoformat("2024-10-01T00:02:00").replace(tzinfo=timezone.utc)
    
    # La file d'attente FIFO (entrée) est [req_A, req_B]
    waiting_requests = [req_A, req_B] 
    
    # ACT
    workers_to_delete, request_worker_pairs = priority_alg.worker_available(
        worker_id, waiting_requests, active_requests=[], running_workers=[worker]
    )
    
    # ASSERT
    # Attendu : Worker assigné à req_B (ultrafast) car la Priorité 0 est supérieure à la Priorité 1.
    assert request_worker_pairs == [(worker_id, req_B.request_id)], "Le Job Ultrafast devrait être sélectionné en premier."
    assert workers_to_delete == []


def test_worker_available_no_immediate_shutdown(
    priority_alg: PriorityBackfillingAlgorithm,
    new_worker: Callable[[int, TCWorkerStatus], TCWorker],
):
    """Teste si le Worker n'est PAS supprimé immédiatement par worker_available s'il n'y a pas de file."""

    # ARRANGE
    worker = new_worker(1, TCWorkerStatus.idle)
    worker_id = worker.worker_id
    
    # ACT
    workers_to_delete, request_worker_pairs = priority_alg.worker_available(
        worker_id, waiting_requests=[], active_requests=[], running_workers=[worker]
    )
    
    # ASSERT
    # Attendu : L'algorithme ne supprime pas immédiatement, il laisse la temporisation à periodic_update.
    assert workers_to_delete == [], "Le Worker ne doit pas être supprimé ici (géré par periodic_update)."
    assert request_worker_pairs == []

# --------------------------------------------------------------------------------

## 🧠 Tests periodic_update (Extinction Lean)

def test_periodic_update_shutdown_after_timeout(
    priority_alg: PriorityBackfillingAlgorithm,
    new_worker: Callable[[int, TCWorkerStatus], TCWorker],
):
    """Teste si le Worker est supprimé après le dépassement du temps d'inactivité (MAX_IDLE_TIME=20s)."""
    
    # ARRANGE
    worker = new_worker(1, TCWorkerStatus.idle)
    # Simuler que le Worker est disponible depuis longtemps (plus que MAX_IDLE_TIME=20s)
    old_time = datetime.now(timezone.utc) - timedelta(seconds=21)
    worker.t_available = old_time 
    
    # ACT
    new_workers, workers_to_delete, request_worker_pairs = priority_alg.periodic_update(
        waiting_requests=[], active_requests=[], running_workers=[worker]
    )
    
    # ASSERT
    # Attendu : Le Worker est supprimé car le timeout est dépassé
    assert workers_to_delete == [worker.worker_id], "Le Worker devrait être supprimé par timeout."
    assert new_workers == []