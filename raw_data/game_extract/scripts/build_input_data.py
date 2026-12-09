"""Build curated input_data/ folders from the extracted Firestone assets.

Usage: python -I build_input_data.py <scratch_out_dir> <sprites_dir> <project_dir>
Never overwrites existing files in input_data (user-made crops are kept).
"""
import difflib
import json
import re
import shutil
import sys
from pathlib import Path

OUT_DIR, SPR_DIR, PROJ = (Path(a) for a in sys.argv[1:4])
INPUT = PROJ / "input_data"
EN: dict[str, str] = json.load(open(OUT_DIR / "en.json", encoding="utf-8"))
EN_KEYS = list(EN)
SPRITES = {p.stem: p for p in SPR_DIR.glob("*.png")}
SPR_NORM = {}
for stem in SPRITES:
    SPR_NORM.setdefault(re.sub(r"[^a-z0-9]", "", stem.lower()), stem)
report: list[str] = []


def clean(s: str | None) -> str | None:
    if s is None:
        return None
    s = re.sub(r"</?(color|b|i|size|sprite)[^>]*>", "", s)
    return re.sub(r"[ \t]+", " ", s).strip()


def T(key: str) -> str:
    if key not in EN:
        raise KeyError(key)
    return clean(EN[key])


def find_key(pattern: str) -> str | None:
    rx = re.compile(pattern, re.I)
    for k in EN_KEYS:
        if rx.search(k):
            return k
    return None


def slug(name: str) -> str:
    s = re.sub(r"['’]", "", name.lower())
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def sprite(*cands: str) -> str | None:
    for c in cands:
        if c in SPRITES:
            return c
        if norm(c) in SPR_NORM:
            return SPR_NORM[norm(c)]
    return None


def put_image(cat: str, name_slug: str, spr: str | None, sub: str = "") -> str | None:
    """Copy sprite into input_data/<cat>/<sub>/<slug>.png; keep existing files."""
    if not spr:
        return None
    d = INPUT / cat / sub if sub else INPUT / cat
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"{name_slug}.png"
    if not dst.exists():
        shutil.copyfile(SPRITES[spr], dst)
    else:
        report.append(f"kept existing {dst.relative_to(PROJ)} (game sprite '{spr}' not copied)")
    return str(dst.relative_to(INPUT / cat)).replace("\\", "/")


def write(cat: str, title: str, intro: list[str], items: list[dict], extra_md: str = "", data_extra=None):
    d = INPUT / cat
    d.mkdir(parents=True, exist_ok=True)
    lines = [f"# {title}", ""]
    for p in intro:
        lines += [p, ""]
    for it in items:
        desc = it.get("description") or "(no in-game description found)"
        img = f" `[{it['image']}]`" if it.get("image") else ""
        lines.append(f"- {it['name']} - {desc}{img}")
    if extra_md:
        lines += ["", extra_md]
    md_name = f"{cat}.md" if not (d / f"{cat}.md").exists() or cat in WRITABLE_MD else f"{cat}_game.md"
    (d / md_name).write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    data = {"title": title, "info": intro, "items": items}
    if data_extra:
        data.update(data_extra)
    (d / f"{cat}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    missing = [it["name"] for it in items if not it.get("image")]
    report.append(f"{cat}: {len(items)} items, {len(items) - len(missing)} with image"
                  + (f"; no image: {', '.join(missing)}" if missing else ""))


# Files we create in this run (safe to regenerate); user's own md files are never touched.
WRITABLE_MD: set[str] = set()
for cat in ("library", "alchemist", "oracle", "expeditions", "map", "heroes", "guardians", "war_machines"):
    if not (INPUT / cat / f"{cat}.md").exists() or (INPUT / cat / f"{cat}.json").exists():
        WRITABLE_MD.add(cat)


def entry(cat, name, desc, spr_cands, sub="", **extra):
    spr = sprite(*spr_cands) if spr_cands else None
    it = {"name": name, "description": desc, "image": put_image(cat, slug(name), spr, sub)}
    if spr:
        it["game_sprite"] = spr
    it.update(extra)
    return it


# ---------------------------------------------------------------- library
ATTR_DESC = {
    "damage": T("cat5/this_is_the_amount_of_health_enemies_lose_when_you_hit_them_"),
    "health": T("cat5/the_damage_your_heroes_can_withstand_before_they_die_"),
    "armor": T("cat5/reduces_the_amount_of_damage_your_heroes_take_from_enemy_attacks_"),
}
LIB = [  # (name key, description key/text, sprite candidates)
    ("cat1/attribute_damage_", "Increases the damage attribute of all heroes. " + ATTR_DESC["damage"], ["attributeDamagex128"]),
    ("cat1/attribute_health_", "Increases the health attribute of all heroes. " + ATTR_DESC["health"], ["attributeHealthx128"]),
    ("cat1/attribute_armor_", "Increases the armor attribute of all heroes. " + ATTR_DESC["armor"], ["attributeArmorx128"]),
    ("cat1/weak_boss_", "cat1/reduces_the_health_of_all_boss_enemies_", ["exposeWeaknessx128"]),
    ("cat1/weak_enemy_", "cat1/reduces_the_health_all_non_boss_enemies_", ["weaklingsx128"]),
    ("cat1/hero_level_up_cost_", "cat1/reduces_the_gold_cost_that_heroes_need_to_level_up_", ["heroLevelUpCostx128"]),
    ("cat1/raining_gold_", "Increases all gold earnings (wiki)", ["rainingGoldx128"]),
    ("cat1/medal_of_honor_", "cat1/increases_the_honor_effect_", ["medalOfHonorx128"]),
    ("cat1/firestone_effect_", "cat1/increases_the_firestone_effect", ["firestoneEffectx128"]),
    ("cat1/scroll_of_speed_effect_", "cat1/increases_the_effect_of_the_scroll_of_speed_", ["scrollOfSpeedx128"]),
    ("cat1/scroll_of_damage_effect_", "cat1/increases_the_effect_of_the_scroll_of_damage_", ["scrollOfDamagex128"]),
    ("cat1/scroll_of_health_effect_", "cat1/increases_the_effect_of_the_scroll_of_health_", ["scrollOfHealthx128"]),
    ("cat1/all_main_attributes_", "cat1/increase_all_main_attributes_of_all_heroes_and_guardians", ["allAtributesx128"]),
    ("cat1/skip_stage_", "cat1/increases_the_chance_to_skip_a_stage_", ["skipStagex128"]),
    ("cat1/skip_wave_", "cat1/increases_the_chance_to_skip_a_wave_", ["skipWavex128"]),
    ("cat1/tank_specialization_", "cat1/increases_all_the_main_attributes_of_heroes_with_tank_specialization_", ["tankSpecx128"]),
    ("cat1/damage_specialization_", "cat1/increases_all_the_main_attributes_of_heroes_with_damage_specialization_", ["damageSpecx128"]),
    ("cat1/healer_specialization_", "cat1/increases_all_the_main_attributes_of_heroes_with_healer_specialization_", ["healerSpecx128"]),
    ("cat1/fist_fight_", "cat1/increases_all_the_main_attributes_of_heroes_with_melee_attack_style_", ["fistFightx128"]),
    ("cat1/precision_", "cat1/increases_all_the_main_attributes_of_heroes_with_ranged_attack_style_", ["precisionx128"]),
    ("cat1/magic_spells_", "cat1/increases_all_the_main_attributes_of_heroes_with_spellcaster_attack_style_", ["magicSpellsx128"]),
    ("cat1/rage_heroes_", "cat1/increases_all_the_main_attributes_of_heroes_with_rage_resource_", ["rageHeroesx128"]),
    ("cat1/mana_heroes_", "cat1/increases_all_the_main_attributes_of_heroes_with_mana_resource_", ["manaHeroesx128"]),
    ("cat1/energy_heroes_", "cat1/increases_all_the_main_attributes_of_heroes_with_energy_resource_", ["energyHeroesx128"]),
    ("cat1/prestigious_", "cat1/increases_the_firestones_you_earn_after_every_prestige_", ["prestigiousx128"]),
    ("cat1/powerless_boss_", "cat1/reduces_the_damage_of_all_boss_enemies_", ["powerlessBossx128"]),
    ("cat1/powerless_enemy_", "cat1/reduces_the_damage_of_all_non_boss_enemies_", ["powerlessEnemyx128"]),
    ("cat1/meteorite_research_", "cat1/unlocks_meteorite_researches_", ["meteoriteResearch", "meteoriteResearches"]),
    ("cat1/guardian_power_", "cat1/increases_damage_of_all_guardians_", ["guardianPowerx128"]),
    ("cat1/projectiles_", "cat1/increases_all_the_main_attributes_of_ranged_and_spellcaster_heroes_", ["projectilesx128"]),
    ("cat1/critical_loot_bonus_", "cat1/increases_the_gold_that_enemies_drop_on_critical_loot_", ["criticalLootBonusx128"]),
    ("cat1/critical_loot_chance_", "cat1/increases_the_chance_for_enemies_to_drop_more_gold_", ["criticalLootChancex128"]),
    ("cat1/meteorite_storm_", "cat1/increases_the_change_of_2_meteorites_hitting_the_ground_instead_of_1", ["meteoriteStormx128", "meteoriteStorm"]),
    ("cat1/intense_training", "cat1/reduces_the_training_cooldown_of_all_guardians_", ["trainerSkillx128"]),
    ("cat1/mission_planning_", "cat1/Reduces_the_duration_of_all_world_map_missions_", ["expeditionerx128"]),  # wiki: old name "Expeditioner"
    ("cat1/leadership_", "cat1/increase_all_the_main_attributes_of_the_leader_", ["leadershipx128"]),
    ("cat1/team_bonus_", "cat1/increase_all_the_main_attributes_of_the_non_leader_heroes_", ["teamBonusx128"]),
    ("cat4/meteorite_hunter_", "cat4/increases_the_chance_to_get_100_more_meteorites_from_the_miner_", ["meteoriteHunterx128"]),
]
lib_items = []
for nk, dk, sc in LIB:
    desc = (T(dk) if dk and dk in EN else dk) if dk else None
    lib_items.append(entry("library", T(nk), desc, sc, key=nk))
# Building / menu art
lib_art = [entry("library", n, None, [s], sub="ui") for n, s in (
    ("Firestone research", "firestoneResearch"), ("Firestone researches", "firestoneResearches"),
    ("Meteorite researches", "meteoriteResearches"), ("Library left", "libraryLeft"),
    ("Library right", "libraryRight"), ("Firestone", "firestone128"), ("Meteorite", "meteorite128"))]
write("library", "Library (Firestone & meteorite research)",
      [f"{T('cat2/Firestones_is_the_prestige_currency_each_firestone_increases_your_total_')}",
       T("cat2/Meteorites_are_falling_from_the_sky_every_60_seconds_you_can_spend_"),
       "Names, descriptions and icons below come from the game's localization and sprites. Tree layouts "
       "(which research is in which Firestone tree, max levels, effects, unlock rules, durations) are server-side "
       "and come from the community wiki: see firestone_trees.md / firestone_trees.json."],
      lib_items, data_extra={"ui_images": lib_art})

# ---------------------------------------------------------------- alchemist
alch_items = [
    entry("alchemist", T("cat1/dragon_blood_currency"), T("cat5/dragon_blood_desc_"), ["dragonBlood128"]),
    entry("alchemist", "Strange dust", T("cat5/strange_dust_desc_"), ["strangeDustIcon128", "strangeDust128"]),
    entry("alchemist", "Exotic coin", T("cat5/exotic_coin_desc_"), ["exoticCoin128"]),
    entry("alchemist", "Elixir of life", T("cat5/elixir_of_life_desc_"), ["elixirOfLife128"]),
    entry("alchemist", T("cat5/star_essense_"), T("cat5/star_essense_desc"), ["starEssence128", "starEssense128", "starEssence"]),
]
alch_art = [entry("alchemist", n, None, [s], sub="ui") for n, s in (
    ("Alchemist avatar", "avatarAlchemist164"), ("Alchemy experiments", "alchemyExperiments"),
    ("Experiments", "experiments"), ("Experiments icon", "experimentsIcon"), ("Experiment background", "experimentBG"),
    ("Amulet of alchemy", "amuletOfAlchemy"), ("Alchemy guild perk", "alchemyx128"))]
write("alchemist", "Alchemist",
      [T("cat2/The_alchemist_can_conduct_experiments_using_different_materials_dragon_"),
       T("cat1/alchemistLockedString"), T("cat2/Reduces_the_duration_of_all_experiments_of_the_alchemist_") + " (Alchemy guild perk)"],
      alch_items, data_extra={"ui_images": alch_art})

# ---------------------------------------------------------------- oracle
rituals = [entry("oracle", T(f"cat5/{k}_"), None, [f"{k}136"], kind="ritual") for k in
           ("harmony", "serenity", "obedience", "concentration")]
glyphs = [entry("oracle", T(f"cat5/glyph_of_{k}_"), T("cat5/use_it_for_blessings_at_the_oracle_"), [f"{k}Glyph128"],
                sub="glyphs", kind="glyph") for k in ("knowledge", "strength", "agility", "perception")]
bless_src = [  # (name, desc, sprite)
    ("Damage", ATTR_DESC["damage"], "attributeDamagex128"),
    ("Health", ATTR_DESC["health"], "attributeHealthx128"),
    ("Armor", ATTR_DESC["armor"], "attributeArmorx128"),
    ("Critical chance", T("cat5/every_time_you_hit_an_enemy_you_have_a_chance_to_do_a_"), "attributeCriticalChancex128"),
    ("Critical damage", T("cat5/the_amount_of_extra_damage_a_critical_strike_does_to_an_enemy_"), "attributeCriticalDamagex128"),
    ("Attack speed", T("cat5/how_many_seconds_your_hero_needs_to_attack_"), "attributeAttackSpeedx128"),
    ("Dodge", T("cat5/every_time_your_heroes_are_attacked_they_have_a_chance_to_dodge_it"), "attributeDodgex128"),
    (T("cat2/battle_cry_"), T("cat5/increases_your_contribution_to_the_fellowship_aura_battle_cry_"), "battleCryx128"),
    (T("cat5/fate_"), T("cat5/increases_your_contribution_to_the_fellowship_aura_fate_"), "fatex128"),
    (T("cat5/virtue_effect_"), T("cat5/increases_the_virtue_effect_"), "virtueAttributte128"),
]
blessings = [entry("oracle", n, d, [s], sub="blessings", kind="blessing") for n, d, s in bless_src]
oracle_art = [entry("oracle", n, d, [s], sub="ui") for n, d, s in (
    ("Oracle avatar", None, "avatarOracle164"), ("Oracle dog avatar", None, "avatarOracleDog164"),
    ("Oracle icon", None, "oracleIcon"), ("Rituals icon", None, "ritualsIcon"), ("Blessings icon", None, "blessingsIcon"),
    ("Virtue", T("cat5/determines_the_level_of_the_oracle_and_increases_the_firestones_you_earn_after_every_prestige_"), "virtue128"),
    ("Oracle's gift", None, "oraclesGift384"), ("Oracle's market icon", None, "oraclesMarketIcon"),
    ("Amulet of insight", T("cat5/increases_the_chance_to_get_100_more_rewards_on_the_oracle_missions_"), "amuletOfInsight"))]
write("oracle", "Oracle",
      [T("cat5/the_oracle_offers_4_unique_rituals_each_lasting_40_minutes_"),
       T("cat5/use_your_glyphs_to_amplify_blessings_and_gain_more_power_you_can_amplify_each_blessing_"),
       T("cat5/virtue_is_a_special_reward_you_earn_by_amplifying_the_oracles_blessings_with_your_"),
       T("cat5/upgrade_the_oracles_level_to_reach_new_milestones_each_milestone_unlocks_"),
       "Rituals: Harmony, Serenity, Obedience, Concentration (images in this folder). "
       "Blessings list is the oracle's attribute set (subfolder blessings/); verify against the in-game screen."],
      rituals + blessings + glyphs, data_extra={"ui_images": oracle_art})

# ---------------------------------------------------------------- expeditions
exp_items = [
    entry("expeditions", T("cat2/expedition_token_currency_"), T("cat5/expedition_token_desc_"), ["expeditionToken128"]),
    entry("expeditions", "Guild coin", T("cat5/guild_coin_desc_"), ["guildCoin128", "guildCoin64"]),
    entry("expeditions", T("cat2/guild_expeditions_"), T("cat2/expeditions_are_special_missions_that_reward_you_with_"), ["expeditions"]),
    entry("expeditions", "Mission planning (library research, formerly Expeditioner)", T("cat1/Reduces_the_duration_of_all_world_map_missions_"), ["expeditionerx128"]),
]
write("expeditions", "Guild expeditions",
      [T("cat2/expeditions_are_special_missions_that_reward_you_with_"),
       T("cat2/since_expeditions_are_bound_to_your_current_guild_the_guild_coins_"),
       T("cat6/if_you_cancel_the_current_expedition_it_will_return_"),
       T("cat5/increase_the_expedition_tokens_you_receive_from_guild_expeditions_"),
       T("cat5/increase_the_guild_coins_you_receive_from_guild_expeditions_"),
       T("cat5/increase_the_change_to_get_100_more_rewards_on_guild_expeditions_on_guild_expeditions_"),
       "Individual expedition names/durations are generated by the server and are not in the client files."],
      exp_items)

# ---------------------------------------------------------------- map
mtypes = [
    ("Scout", "cat1/Scout_mission_", "cat2/Scout_missions_are_the_shortest_in_duration_with_an_average_time_of_", "missionScoutIcon"),
    ("Adventure", "cat1/Adventure_mission_", "cat2/Adventure_missions_duration_is_1_hour_on_average_they_reward_you_", "missionAdventureIcon"),
    ("War", "cat1/War_mission_", "cat2/War_missions_duration_is_2_hours_on_average_they_reward_you_with_1_", "missionWarIcon"),
    ("Monster", "cat1/Monster_mission_", "cat2/Monster_missions_have_33_chance_to_appear_every_time_new_missions_", "missionMonsterIcon"),
    ("Dragon", "cat1/Dragon_mission_", "cat2/Dragon_missions_appear_every_time_new_missions_are_generated_", "missionDragonIcon"),
    ("Naval", "cat1/Naval_mission_", "cat2/Naval_missions_have_25_change_to_appear_every_time_new_missions_", "missionNavalIcon"),
    ("Titan", "cat4/titan_mission_", "cat4/titan_missions_have_25_change_to_appear_every_time_new_missions_", "titanMissionIcon"),
    ("Shadow", "cat6/shadow_mission_", "cat6/shadow_missions_have_25_change_to_appear_every_time_new_missions_", "missionShadowIcon"),
    ("Sacred", "cat7/sacred_mission_", "cat7/sacred_missions_have_25_chance_to_appear_every_time_new_missions_", "missionSacredIcon"),
    ("Mystery", "cat5/mystery_mission_", "cat4/during_the_event_every_time_the_missions_on_the_map_refresh_there_will_be_1_mission_rewarding_you_with_1_mystery_box_", "missionMysteryBoxIcon"),
]
map_items = []
for short, nk, dk, spr in mtypes:
    it = entry("map", T(nk), T(dk), [spr], kind="mission_type")
    done = sprite(spr.replace("Icon", "Completed"))
    if done:
        it["image_completed"] = put_image("map", slug(T(nk)) + "_completed", done)
    map_items.append(it)
# Individual missions: names block (2131..2194) pairs with descriptions block (2195..2258)
i0 = EN_KEYS.index("cat3/jungle_terror_")
i1 = EN_KEYS.index("cat3/a_mysterious_monster_is_terrorizing_the_villagers_")
missions = [{"name": T(EN_KEYS[i0 + j]), "description": T(EN_KEYS[i1 + j])} for j in range(i1 - i0)]
assert "pirate" in missions[-1]["description"].lower() and "hydra" in missions[-3]["description"].lower()
map_art = [entry("map", n, d, [s], sub="ui") for n, d, s in (
    ("Map icon", None, "mapIcon"), ("Squads", T("cat5/squads_desc_"), "squadsIcon"),
    ("Honor", T("cat5/honor_desc_"), "honorIcon128"), ("World map left", None, "worldmapLeft"),
    ("World map right", None, "worldmapRight"), ("World map tile", None, "worldMapTile"),
    ("Silver mission stars", T("cat7/silver_missions_require_twice_as_many_squads_"), "silverMissionStars"),
    ("Mission frame", None, "missionFrame"), ("Mission frame active", None, "missionFrameActive"))]
ranks = [T(f"cat1/{r}_") for r in ("Champion", "Lieutenant", "Centurion", "Commander", "General", "Warlord", "Hero", "Vanquisher", "Conqueror")]
mission_md = "## Map missions (name - description)\n\n" + "\n".join(f"- {m['name']} - {m['description']}" for m in missions)
write("map", "World map missions",
      [T("cat2/This_is_the_world_map_of_alandria_in_this_map_you_can_do_missions_and_"),
       T("cat2/Honor_is_the_basic_reward_of_the_missions_you_need_that_in_order_"),
       T("cat2/Rank_defines_how_many_squads_you_can_send_simultaneously_in_"),
       T("cat7/silver_missions_require_twice_as_many_squads_"),
       "Ranks (low to high): " + ", ".join(ranks) + " (higher ranks exist; names are server-driven)."],
      map_items, extra_md=mission_md,
      data_extra={"missions": missions, "ranks": ranks, "ui_images": map_art})

# ---------------------------------------------------------------- heroes
RES = {0: "Rage", 1: "Mana", 2: "Energy"}
heroes_raw = json.load(open(OUT_DIR / "heroes_raw.json", encoding="utf-8"))
ICON_OVERRIDE = {  # spellId -> sprite (names that don't follow <hero><SpellId>)
    "HolyShield": "vaeriusHolyShield", "Dynamite": "finDynamite", "TimeBomb": "finTimeBomb", "Mortar": "finMortar",
    "NormalPunch": "amunNormalAttack", "FlameOfTheDepths": "flameOfDepthsYamanoth", "Broadside": "boardside",
    "Retribution": "laylaHoly", "WardOfProtection": "laylaOath", "LightAndFire": "laylaCloud",
}
SPELL_KEY_ALIAS = {"FireBlast": "Firestblast"}  # typo in the game's localization keys


def block_lines(spells) -> list[str]:
    """Newer heroes: consecutive ability-name keys followed by their description lines (in ability order,
    but a single ability can have several lines, so they are not split per ability)."""
    idx = sorted(EN_KEYS.index(s["translationTerm"]) for s in spells if s["translationTerm"] in EN)
    run = [i for i in idx if i - 1 in idx or i + 1 in idx]
    if len(run) < 2:
        return []
    lines, j = [], max(run) + 1
    while j < len(EN_KEYS):
        v = clean(EN[EN_KEYS[j]])
        if len(v) < 45 and not v.endswith("."):
            break
        lines.append(v)
        j += 1
    return lines
hero_items, hero_md = [], ["## Abilities", ""]
for h in heroes_raw:
    code = "Garret" if h["name"] == "GarretHero" else h["name"]
    low = code.lower()
    name_key = find_key(rf"^cat\d/{low}_$")
    name = T(name_key) if name_key else code
    story_key = find_key(rf"^story/{low}_$") or ("story/ricky_" if low == "rickie" else None)
    skins = [k for k in EN_KEYS if k.lower().startswith(f"story/{low}_") and k.lower() != f"story/{low}_"]
    avatar = sprite(f"avatar{code}164", f"{low}Avatar164", f"avatar{code}112", f"{low}Avatar112",
                    "avatarValerious164" if low == "valerius" else "")
    if not avatar:
        avatar = next((s for s in SPRITES if re.fullmatch(rf"avatar\d+{code}164", s, re.I)), None)
    abilities = []
    for n_sp, sp in enumerate(h["spells"]):
        sid = sp["spellId"]
        aname = T(sp["translationTerm"]) if sp["translationTerm"] in EN else re.sub(r"(?<!^)(?=[A-Z])", " ", sid)
        prefixes = (norm(code + sid), norm(code + aname), norm(code + SPELL_KEY_ALIAS.get(sid, sid)))
        dkeys = [k for k in EN_KEYS if "ability" in k.lower()
                 and norm(k.split("/", 1)[1]).startswith(prefixes)]
        desc = " ".join(T(k) for k in dkeys) or None
        # ability icon: <hero><SpellId> (with typo tolerance)
        spr = sprite(ICON_OVERRIDE.get(sid, ""), f"{low}{sid}", f"{low}{sid}_", f"{sid}{code}", sid)
        if not spr:
            pool = [s for s in SPR_NORM if s.startswith(low)]
            m = difflib.get_close_matches(norm(low + sid), pool, n=1, cutoff=0.8)
            spr = SPR_NORM[m[0]] if m else None
        img = put_image("heroes", f"{slug(name)}_{slug(aname)}", spr, sub="abilities")
        abilities.append({"name": aname, "description": desc, "image": img, "game_sprite": spr,
                          "slot": sp["nativeSlot"], "cost": sp["cost"], "cooldown_s": sp["cooldownDuration"],
                          "combo_points_cost": sp["comboPointsCost"]})
    ability_texts = []
    if any(not a["description"] for a in abilities):
        ability_texts = block_lines(h["spells"])
        if len(ability_texts) == len(abilities):  # one line per ability -> unambiguous
            for a, t in zip(abilities, ability_texts):
                a["description"] = a["description"] or t
            ability_texts = []
    it = {"name": name, "resource": RES.get(h["resourceType"], h["resourceType"]),
          "ability_texts": ability_texts,
          "description": (T(story_key)[:400] + "…") if story_key else None,
          "story": T(story_key) if story_key else None,
          "skins": [{"key": k, "story": T(k)} for k in skins],
          "image": put_image("heroes", slug(name), avatar), "game_sprite": avatar, "abilities": abilities}
    hero_items.append(it)
    hero_md.append(f"### {name} ({it['resource']})")
    for a in abilities:
        img = f" `[{a['image']}]`" if a["image"] else ""
        hero_md.append(f"- {a['name']} (cost {a['cost']:g}, cd {a['cooldown_s']:g}s) - {a['description'] or '(see ability text below)'}{img}")
    if ability_texts:
        hero_md.append("- Ability text (in ability order, not split per ability): " + " | ".join(ability_texts))
    hero_md.append("")
md_items = [{"name": f"{h['name']} ({h['resource']})", "description": (h["story"] or "")[:250].replace("\n", " ") + "…",
             "image": h["image"]} for h in hero_items]
write("heroes", "Heroes", [
    "Heroes in unlock order (from the game's HeroRoster). Resource type and ability cost/cooldown come from the hero "
    "ScriptableObjects; class/specialization/attack style are server data and not in the client files. "
    "{0}/{1} in ability text are values filled in by the game. Full stories and skin stories are in heroes.json.",
    "Specializations: " + " ".join(T(k) for k in ("cat1/tank_info_desc", "cat1/damage_info_desc", "cat1/healer_info_desc"))],
    md_items, extra_md="\n".join(hero_md))
# write() stores the md-summary list; replace json items with the full records
hj = INPUT / "heroes" / "heroes.json"
data = json.loads(hj.read_text(encoding="utf-8"))
data["items"] = hero_items
hj.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------------------------------------------------------------- guardians
GUARD = {
    "Grace": ["Fairy", "Nymph", "Valkyrie", "Angel", "Archangel"],
    "Vermilion": ["YoungDragon", "TopazDragon", "FireDragon", "RubyDragon", "AncientBatleDragon"],
    "Ankaa": ["TheHatchling", "TheYoungPhoenix", "TheTenaciousPhoenix", "TheRadiantPhoenix", "TheUltimatePhoenix"],
    "Azhar": [],
}
g_items = []
for g, forms in GUARD.items():
    evos = []
    for i, f in enumerate(forms):
        spr = sprite(f"avatar{f}164", f"avatar{f}")
        nm = re.sub(r"(?<!^)(?=[A-Z])", " ", f).replace("Batle", "Battle")
        evos.append({"evolution": i + 1, "name": nm, "image": put_image("guardians", slug(f"{g}_{nm}"), spr), "game_sprite": spr})
    if g == "Azhar":
        for nm, s in (("Ghul", "ghulAvatar164"), ("Ifrit", "ifritAvatar164")):
            evos.append({"name": nm, "image": put_image("guardians", slug(f"azhar_{nm}"), sprite(s)), "game_sprite": s})
    stories = {k.split("/")[1].rstrip("_"): T(k) for k in EN_KEYS if k.lower().startswith(f"story/{g.lower()}_")}
    name = T(f"cat4/{g.lower()}_") if f"cat4/{g.lower()}_" in EN else g
    first = next(iter(stories.values()), None)
    g_items.append({"name": name, "description": (first[:300] + "…") if first else None,
                    "image": evos[0]["image"] if evos else None, "evolutions": evos, "stories": stories})
write("guardians", "Guardians", [
    T("cat2/The_power_of_your_guardian_can_be_increased_by_doing_strengthening_"), T("cat5/strange_dust_desc_")], g_items)

# ---------------------------------------------------------------- war machines
WM = ["Goliath", "Fortress", "Thunderclap", "FireCracker", "Aegis", "Judgement", "Curator", "Sentinel",
      "Harvester", "Talos", "Earthshatter", "Cloudfist", "Hunter"]
wm_items = []
for w in WM:
    k = f"cat3/{w.lower()}_ability_desc_"
    wm_items.append(entry("war_machines", re.sub(r"(?<!^)(?=[A-Z])", " ", w).replace("Fire Cracker", "Firecracker"),
                          T(k) if k in EN else None, [f"{w}164", f"{w.lower()}164", f"{w}112"]))
write("war_machines", "War machines", [T("cat5/blueprints_desc_"), T("cat5/the_engineer_bonus_increases_all_the_main_attributes_of_all_the_war_machines_"),
                                       T("cat5/the_chance_to_trigger_the_ability_of_the_war_machine_")], wm_items)

# ---------------------------------------------------------------- currencies (extra; user's currencies.md untouched)
cur_items = []
for k in EN_KEYS:
    m = re.match(r"^cat[56]/([a-z_]+?)(?:_currency)?_desc_?$", k)
    if not m:
        continue
    base = m.group(1)
    if base in ("seasonal_event", "stars_of_recognition", "tome_of_power") or any(c["key"].endswith(f"/{base}_desc_") for c in cur_items):
        continue
    nk = next((c for c in (f"cat1/{base}_currency", f"cat2/{base}_currency_", f"cat5/{base}_", f"cat6/{base}_", f"cat2/{base}_",
                          f"cat1/{base}_", f"cat5/{base}_currency_") if c in EN), None)
    name = T(nk) if nk else base.replace("_", " ").capitalize()
    camel = re.sub(r"_([a-z])", lambda x: x.group(1).upper(), base)
    cur_override = {"prestige_token": "epicPrestigeToken128", "mystery_box": "mysteryBoxx100",
                    "campaign_stars": "starCampaignMission", "contract": "contracts128", "star_essense": "starEssence128",
                    "twilight_hourglass": "hourglassCurrency128", "spirit": "spiritLevel128", "guild_coin": "guildCoin64",
                    "gold": "gold100"}
    cands = [cur_override.get(base, ""), f"{camel}128", f"{camel}Icon128", f"{camel}128x128", f"{camel}_128x128", camel, f"{camel}64",
             f"{camel.rstrip('s')}128", f"{camel.rstrip('s')}_128x128", f"{camel.rstrip('s')}128x128", f"{camel}Icon"]
    it = entry("currencies", name, T(k), cands, key=k)
    cur_items.append(it)
write("currencies", "Currencies (from game files)", [
    "Generated from the game localization; the hand-written currencies.md and your existing images are kept as-is."], cur_items)

print("\n".join(report))
