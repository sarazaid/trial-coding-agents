"""Données de démonstration du lot « activité » : les lives que Twitch aurait signalés en direct à « Chaîne démo »
(stream.online, puis stream.offline) sur trente jours, pour le bloc « Ton activité » de /app/tableau-de-bord
(voilaclip/activite.py). Appelé par scripts/seed_demo.py.

Le live de la vidéo prête (VOD Twitch du soir J-5) y est AUSSI, vu en direct : le bloc le compte une seule fois. La
chaîne Twitch de démonstration est reliée depuis la création de l'espace : chaque jour est suivi.

Tout est fictif et idempotent (identifiants fixes). Aucune vidéo, aucune tâche : rien ne se récupère ni ne se publie.
"""
from __future__ import annotations

from datetime import timedelta

from scripts import seed_demo

# Les soirs de live : (il y a combien de jours, heure de début, minute, durée en minutes). J-5 : la vidéo prête.
SOIREES = ((28, 20, 0, 185), (26, 21, 0, 140), (24, 20, 30, 210), (21, 14, 0, 95), (21, 20, 45, 170),
           (19, 21, 0, 160), (17, 20, 0, 240), (14, 20, 30, 150), (12, 21, 15, 130), (10, 20, 0, 195),
           (7, 20, 30, 225), (3, 21, 0, 152), (1, 20, 0, 118))


def seed(s, ctx: dict) -> dict:
    from voilaclip.models import Connection, LiveSession, Source

    compte, maintenant = ctx["compte"], ctx["maintenant"]
    twitch = ctx["connexions"]["twitch"]
    s.get(Connection, twitch.id).created_at = compte.created_at   # reliée dès l'ouverture de l'espace
    lives = 0
    for il_y_a, heure, minute, minutes in SOIREES:
        debut = seed_demo._heure(maintenant, -il_y_a, heure, minute)
        seed_demo._poser(s, LiveSession, seed_demo.identifiant(f"live:{il_y_a}:{heure}"), account_id=compte.id,
                         channel_id=twitch.external_id, stream_id=f"demo-stream-{il_y_a}-{heure}", started_at=debut,
                         ended_at=debut + timedelta(minutes=minutes))
        lives += 1
    # Le soir de la vidéo prête : vu en direct (fin signalée 40 s après la fin de la VOD), et importé.
    prete = s.get(Source, seed_demo.SOURCE_PRETE)
    seed_demo._poser(s, LiveSession, seed_demo.identifiant("live:video-prete"), account_id=compte.id,
                     channel_id=twitch.external_id, stream_id="demo-stream-video-prete", started_at=prete.recorded_at,
                     ended_at=prete.recorded_at + timedelta(seconds=prete.duration + 40))
    return {"lives": lives + 1}
