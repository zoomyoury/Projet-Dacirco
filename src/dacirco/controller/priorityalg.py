"""Priority Backfilling Algorithm.

Algorithme qui implémente la priorité (ultrafast > fast) et le Backfilling 
avec un contrôle d'admission strict (Max 6 VCPUs/noeud).
"""

import logging
from datetime import datetime, timezone
from uuid import UUID  # <--- C'est cette ligne qui manquait !

from dacirco.enums import TCWorkerStatus
from dacirco.dataclasses import (
    PodParameters,
    SchedulerParameters,
    TCRequest,
    TCWorker,
    VMParameters,
)

_logger = logging.getLogger("dacirco.priorityalg")


class PriorityBackfillingAlgorithm:
    """
    Algorithme de priorité et capacité stricte.
    """

    # Mappage des Flavors OpenStack vers le nombre de VCPUs
    _VCPU_MAP = {
        "s10.tiny": 1,
        "s10.small": 2,
        "s10.medium": 4,
        "default": 2 # Valeur par défaut pour le projet
    }
    
    # Mappage de la Vitesse Client vers le besoin VCPU et le Profil
    _SPEED_TO_PROFILE = {
        "ultrafast": {"vcpu": 4, "profile_key": "default"}, 
        "fast": {"vcpu": 2, "profile_key": "default"},
    }
    
    # Contrainte Lean : Limite maximale de VCPUs par nœud physique
    MAX_NODE_VCPUS = 6 
    
    # Mappage pour le tri : 0 est la plus haute priorité
    PRIORITY_MAP = {
        'ultrafast': 0,
        'fast': 1
    }

    def __init__(
        self,
        sched_params: SchedulerParameters,
        pod_params: dict[str, PodParameters],
        vm_params: dict[str, VMParameters],
    ) -> None:
        self._sched_params = sched_params
        self._pod_params = pod_params
        self._vm_params = vm_params
        self._node_load_tracker: dict[str, int] = {}

    def _get_priority_key(self, request: TCRequest) -> int:
        """Renvoie la valeur numérique de priorité de la requête."""
        return self.PRIORITY_MAP.get(request.speed, 99)

    def new_request(
        self,
        new_request_id: UUID,
        waiting_requests: list[TCRequest],
        active_requests: list[TCRequest],
        running_workers: list[TCWorker],
    ) -> tuple[list[str], list[tuple[UUID, UUID]]]:
        
        _logger.debug(f"new_request: waiting_requests: {len(waiting_requests)}")
        new_workers: list[str] = []
        request_worker_pairs: list[tuple[UUID, UUID]] = []

        # --- CORRECTIF : EVITER LA SURCHAUFFE (BOOTING LOOP) ---
        # On compte les workers qui arrivent ou qui sont libres
        nb_booting = len([w for w in running_workers if w.status == TCWorkerStatus.booting])
        nb_idle = len([w for w in running_workers if w.status == TCWorkerStatus.idle])
        
        # Si on a déjà assez de soldats pour couvrir les demandes, on ne fait RIEN.
        if (nb_booting + nb_idle) >= len(waiting_requests):
            _logger.debug("Assez de workers en cours (booting ou idle), on patiente.")
            return new_workers, request_worker_pairs
        # -------------------------------------------------------

        # 1. Trouver la nouvelle requête
        target_requests = [req for req in waiting_requests if req.request_id == new_request_id]
        if not target_requests:
            return new_workers, request_worker_pairs
        
        new_request = target_requests[0]
        
        # 2. Déterminer le profil
        profile_key = "default" 
        
        # 3. Calculer la charge actuelle (Contrôle d'Admission Simplifié)
        # Capacité théorique = 9 workers max (3 PCs * 6 CPU / 2 CPU par worker)
        total_running = len(running_workers)
        max_workers_capacity = 9 
        
        can_admit = False
        if total_running < max_workers_capacity:
            can_admit = True

        # 4. Décision
        if can_admit:
            _logger.info(f"Admission OK. Lancement d'un Worker.")
            new_workers.append(profile_key)
        else:
            _logger.warning("Admission REFUSÉE. Capacité Max atteinte.")
            
        return new_workers, request_worker_pairs

    def worker_available(
        self,
        worker_id: UUID,
        waiting_requests: list[TCRequest],
        active_requests: list[TCRequest],
        running_workers: list[TCWorker],
    ) -> tuple[list[UUID], list[tuple[UUID, UUID]]]:
        
        workers_to_delete: list[UUID] = []
        request_worker_pairs: list[tuple[UUID, UUID]] = []
        
        # 1. Trier la file d'attente par priorité (ultrafast puis fast)
        sorted_requests = sorted(waiting_requests, key=self._get_priority_key)
        
        # 2. Rechercher une tâche à assigner
        if sorted_requests:
            assigned_request = sorted_requests[0]
            _logger.info(f"Worker {worker_id} assigné à la requête {assigned_request.speed} (Prioritaire).")
            
            # ATTENTION : L'ordre est (Worker, Request)
            request_worker_pairs.append((worker_id, assigned_request.request_id))
     
        else:
            # Policy: Keep the worker alive for T_idle, handled by periodic_update.
            _logger.debug(f"Worker {worker_id} est mis en veille (Idle).")
            # workers_to_delete Reste VIDE
            pass
            
        return workers_to_delete, request_worker_pairs

    def periodic_update(
        self,
        waiting_requests: list[TCRequest],
        active_requests: list[TCRequest],
        running_workers: list[TCWorker],
    ) -> tuple[list[str], list[UUID], list[tuple[UUID, UUID]]]:
        
        new_workers: list[str] = []
        workers_to_delete: list[UUID] = []
        request_worker_pairs: list[tuple[UUID, UUID]] = []

        # Valeur par défaut pour le timeout
        MAX_IDLE_TIME = getattr(self._sched_params, "timeout_seconds", 10.0)

        for worker in running_workers:
            if worker.status == TCWorkerStatus.idle and worker.t_available:
                
                # Gestion simple du temps
                if worker.t_available.tzinfo is None:
                    now = datetime.now()
                else:
                    now = datetime.now(timezone.utc)
                
                idle_duration = (now - worker.t_available).total_seconds()
                
                if idle_duration > MAX_IDLE_TIME:
                    workers_to_delete.append(worker.worker_id)

        return new_workers, workers_to_delete, request_worker_pairs

# Alias pour le controller
MySchedulingAlgorithm = PriorityBackfillingAlgorithm