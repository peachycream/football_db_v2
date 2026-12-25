"""Builders: derived tables rebuilt wholly from core tables. id -> callable(conn) -> report dict."""
from . import dashboard, devy, env, fantasy, identity, idp_cfbd, idp_model, idp_outlook, idp_prospect, idp_ras, landscape_live, landscape_seed, landscape_snaps, matchup, participation, recap_points, roster_value, trinity


def _identity(conn):
    r = identity.build(conn, apply=True)
    r["summary"] = f"{r['players']} players, {r['player_ids']} ids, {r['quarantined']} quarantined"
    return r


BUILDERS = {"identity.build": _identity, "fantasy.config": fantasy.build, "participation.seam": participation.build, "env.build": env.build,
            "dashboard.build": dashboard.build,
            "idp_model.build": idp_model.build, "idp_prospect.outcomes": idp_prospect.build, "idp_prospect.cfbd_bridge": idp_cfbd.build_bridge, "idp_prospect.ras_bridge": idp_ras.build_bridge, "idp_prospect.features": idp_prospect.build_features, "idp_outlook.build": idp_outlook.build, "trinity.build": trinity.build, "matchup.build": matchup.build, "devy.identity": devy.build, "recap_points.build": recap_points.build,
            "roster_value.build": roster_value.build, "landscape.seed": landscape_seed.build,
            "landscape.live": landscape_live.build, "landscape.snaps": landscape_snaps.build}
