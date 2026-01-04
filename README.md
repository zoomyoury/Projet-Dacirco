# Projet-Dacirco
Optimisation d'ordonnancement Cloud pour le transcodage vidéo. Développement de schedulers personnalisés (Priorityalg &amp; Momentum) et analyse comparative des performances (QoS vs Coût) sur Kubernetes et OpenStack.
DaCirco - Cloud Resource Management & Video Transcoding Scheduling

 Présentation du Projet

Le projet DaCirco est une étude approfondie sur l'ordonnancement (scheduling) des ressources cloud pour un service de transcodage vidéo. L'objectif est de trouver le meilleur compromis entre la Qualité de Service (QoS) pour l'utilisateur et l'Optimisation des Coûts (Lean) pour l'infrastructure.

Ce projet a été testé sur deux environnements majeurs : Kubernetes (Pods) et OpenStack (VMs).

 Algorithmes Développés

Dans le cadre de ce projet, j'ai conçu et implémenté deux algorithmes d'ordonnancement :

1. PriorityAlg (QoS Focused)

Algorithme basé sur la différenciation de service.

Mécanisme : Gestion de files d'attente prioritaires (ultrafast vs fast) couplée à un contrôle d'admission strict basé sur la charge CPU.

Performance : Réduction de 59% de la latence maximale sur Kubernetes en amortissant la pénalité de "Cold Start".

2. Momentum (Traffic Focused)

Algorithme basé sur l'intensité du trafic.

Mécanisme : Utilise un score de trafic avec une fonction de décroissance (decay) pour gérer dynamiquement l'extinction des workers.

Avantage : Évite les oscillations (arrêts/redémarrages fréquents) lors des arrivées en rafale.

 Résultats Clés

L'analyse comparative a mis en évidence l'impact de l'infrastructure sur les algorithmes :

Plateforme

Avantage

Inconvénient

Kubernetes

Très réactif (Cold start < 5s)

Sensible aux surcharges CPU

OpenStack

Isolation forte (Charge stable)

Temps de provisioning lourd (> 50s)

Conclusion : Le PriorityAlg est l'algorithme optimal pour Kubernetes, offrant le meilleur compromis QoS/Coût.

 Technologies utilisées

Orchestration : Kubernetes, OpenStack.

Langages : Python (Pandas, Matplotlib, Seaborn).

Données : SQLite, CSV, Prometheus metrics.

 Structure du Repo

controller/ : Code source des schedulers (PriorityAlg, Momentum).

tests/ :  tests et fichiers statistiques.

img/ : Graphiques rapports de synthèse.

[CPU moyen OS](img/CPU_moyen_openstack.png)
[Temps d'attente](img/temps_attentes.png)
[Temps de latence Kubernetes](img/Latence.png)
[Temps de latence Kubernetes](img/CPU_moyen_kubernetes.png)
[Temps d'attente moyen](img/Tmps_attentes.png)
[Kubernetes vs Openstack](img/kube_vs_os.png)
[Kubernetes vs Openstack](img/kube_vs_os.png)


👤 Auteur

Oumar SALL - Groupe pcloud-f25-g17

Projet réalisé dans le cadre du module Cloud Computing.
