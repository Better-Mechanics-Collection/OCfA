#!/usr/bin/env python3
"""Battalion capacity calculator and math checker for OCfA.

Re-computes OCfA_calculate_battalion_capacity_formula outside the game so a
number on the "Deployed Battalion Capacity" tooltip can be reproduced, and so a
balance change can be modelled before it is written into script.

Source of truth: common/scripted_effects/OCfA.scripted_effects.txt
  - the @constants are READ FROM THAT FILE at run time (not copied here), so a
    balance edit is picked up automatically;
  - the formula STRUCTURE is hard-coded below. If the script's steps change,
    update calc_capacity() to match, then run --selftest.

--------------------------------------------------------------------------
INSTRUCTIONS FOR AN AI (read before using or editing)
--------------------------------------------------------------------------
1. Reproduce before you theorise. Take the numbers off the tooltip and run:
     python tools/battalion_capacity_check.py \\
        --core-pop-k 134133.1 --noncore-pop-k 1586.7 --states 58 \\
        --mil 1238 --civ 1865 --dock 237 --cg 0.2340 --major
   The tooltip shows: Core/Non-Core "Pop" (thousands), "Owned States",
   Military/Civilian Factories, Naval Dockyards, "Current Consumer Goods"
   (this is --cg) and the final capacity. Match within +-2 battalions. A bigger
   gap means the script and this tool have diverged: re-read the script first.
2. The tooltip's "Strain Factor" is the STRAIN, not the divisor. The divisor is
   1 + strain. Strain = military_factories * upkeep * efficiency.
3. "Industrial Efficiency" on the tooltip = 1 - consumer goods share (clamped
   0..1). It multiplies capacity AND enters the strain.
4. Use --sweep-mil to see how capacity responds to military factories under
   the script's strain and the what-if strain modes (capped, log). The what-if
   modes are NOT in the game; they exist to size a fix before editing script.
5. Always say what was computed (this tool), what was read from the tooltip,
   and what was inferred. Do not claim a fix works until it has been run in
   game and the tooltip re-read.
6. Known small gap: the tooltip's factory weight (8192.5 in the Reichsflagge
   sample) is ~19 above the weights computed from its own factory counts. The
   cause is not identified, so selftest allows +-2 on capacity.

Requires only the Python standard library.
"""
import argparse
import math
import re
import sys
from pathlib import Path

MOD_ROOT = Path(__file__).resolve().parent.parent
EFFECTS = MOD_ROOT / "common" / "scripted_effects" / "OCfA.scripted_effects.txt"

NEEDED = [
    "OCfA_pop_core_weight", "OCfA_pop_non_core_weight", "OCfA_pop_divisor",
    "OCfA_state_weight", "OCfA_mil_weight", "OCfA_civ_weight",
    "OCfA_dockyard_weight", "industry_scaling_multiplier", "min_industry_factor",
    "OCfA_upkeep_per_military", "OCfA_is_major_mult", "OCfA_has_war_mult",
    "OCfA_min_capacity", "OCfA_max_capacity",
]


def load_constants(overrides):
    if not (MOD_ROOT / "descriptor.mod").exists() or not EFFECTS.exists():
        sys.exit(f"Refusing to run: {MOD_ROOT} does not look like the OCfA mod root "
                 f"(need descriptor.mod and {EFFECTS.name}).")
    consts = {}
    for line in EFFECTS.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        m = re.match(r"^@(\w+)\s*=\s*(-?[\d.]+)", line)
        if m:
            consts[m.group(1)] = float(m.group(2))
    for item in overrides or []:
        k, _, v = item.partition("=")
        consts[k] = float(v)
    missing = [n for n in NEEDED if n not in consts]
    if missing:
        sys.exit(f"Constants not found in script: {missing}")
    return consts


def strain_divisor(strain, mode, cap):
    if mode == "script":
        return 1.0 + strain
    if mode == "capped":
        return 1.0 + min(strain, cap)
    if mode == "log":
        return 1.0 + math.log1p(strain)
    raise ValueError(mode)


def calc_capacity(c, a, strain_mode="script"):
    """Mirrors OCfA_calculate_battalion_capacity_formula. Returns a dict."""
    core = a["core_pop_k"] * c["OCfA_pop_core_weight"] * (1 + a["core_bonus"]) / c["OCfA_pop_divisor"]
    noncore = a["noncore_pop_k"] * c["OCfA_pop_non_core_weight"] * (1 + a["noncore_bonus"]) / c["OCfA_pop_divisor"]
    base = (core + noncore) * (1 + a["pop_bonus"]) + a["states"] * c["OCfA_state_weight"]

    F = (a["mil"] * c["OCfA_mil_weight"] + a["civ"] * c["OCfA_civ_weight"]
         + a["dock"] * c["OCfA_dockyard_weight"]) * (1 + a["factory_bonus"])
    industry = max(c["min_industry_factor"],
                   ((F - base) / (F + base) + 1) * c["industry_scaling_multiplier"])

    eff = max(0.0, min(1.0, 1.0 - a["cg"])) if a["mob"] else 1.0
    cap = base * industry * eff

    strain = 0.0
    div = 1.0
    if a["strain_on"]:
        strain = max(0.0, a["mil"] * c["OCfA_upkeep_per_military"] * eff)
        div = strain_divisor(strain, strain_mode, a["strain_cap"])
        cap /= div

    cap += a["limit_bonus"]
    if a["major"]:
        cap *= c["OCfA_is_major_mult"]
    if a["war"]:
        cap *= c["OCfA_has_war_mult"]
    final = round(max(c["OCfA_min_capacity"], min(c["OCfA_max_capacity"], cap)))
    return dict(base=base, F=F, industry=industry, eff=eff, strain=strain,
                divisor=div, raw=cap, cap=final)


def defaults(**kw):
    a = dict(core_pop_k=0, noncore_pop_k=0, states=0, mil=0, civ=0, dock=0, cg=0.0,
             core_bonus=0, noncore_bonus=0, pop_bonus=0, factory_bonus=0, limit_bonus=0,
             major=False, war=False, mob=True, strain_on=True, strain_cap=2.0)
    a.update(kw)
    return a


# Cases read off two in-game tooltips (screenshots, 2026-12-02 ticket).
TOOLTIP_CASES = [
    ("Reichsflagge sample", defaults(core_pop_k=134133.1, noncore_pop_k=1586.7, states=58,
                                     mil=1238, civ=1865, dock=237, cg=0.2340, major=True), 1145),
    ("US sample", defaults(core_pop_k=209367.1, noncore_pop_k=52419.1, states=56,
                           mil=602, civ=538, dock=112, cg=0.3654, major=True), 1937),
]


def selftest(c):
    ok = True
    for name, a, shown in TOOLTIP_CASES:
        got = calc_capacity(c, a)["cap"]
        good = abs(got - shown) <= 2
        ok &= good
        print(f"[{'PASS' if good else 'FAIL'}] {name}: tool={got} game={shown}")
    print("Selftest compares against two tooltip readings; it validates the formula "
          "only while the script's constants and structure are unchanged.")
    return ok


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--core-pop-k", type=float, default=0, help="core-state population, thousands")
    p.add_argument("--noncore-pop-k", type=float, default=0, help="non-core population, thousands")
    p.add_argument("--states", type=float, default=0, help="owned states")
    p.add_argument("--mil", type=float, default=0, help="military factories")
    p.add_argument("--civ", type=float, default=0, help="civilian factories")
    p.add_argument("--dock", type=float, default=0, help="naval dockyards")
    p.add_argument("--cg", type=float, default=0.0,
                   help="'Current Consumer Goods' as a fraction (0.234 = 23.4%%)")
    p.add_argument("--major", action="store_true", help="country is a major (x is_major_mult)")
    p.add_argument("--war", action="store_true", help="country is at war (x has_war_mult)")
    p.add_argument("--no-mob", action="store_true", help="mobilization rule OFF (efficiency = 1)")
    p.add_argument("--no-strain", action="store_true", help="strain rule OFF")
    p.add_argument("--strain-mode", choices=["script", "capped", "log"], default="script",
                   help="script = current game behaviour; capped/log = what-ifs")
    p.add_argument("--strain-cap", type=float, default=2.0, help="cap for --strain-mode capped")
    p.add_argument("--load", type=float, help="current battalion load, to print the ratio")
    for k in ("core_bonus", "noncore_bonus", "pop_bonus", "factory_bonus", "limit_bonus"):
        p.add_argument("--" + k.replace("_", "-"), type=float, default=0,
                       help="value of the matching OCfA_battalion_limit_* modifier")
    p.add_argument("--sweep-mil", help="comma list of military factory counts; compares strain modes")
    p.add_argument("--const", action="append", metavar="NAME=VALUE",
                   help="override a @constant for a what-if (repeatable)")
    p.add_argument("--selftest", action="store_true", help="check against the two tooltip samples")
    args = p.parse_args()

    c = load_constants(args.const)
    if args.selftest:
        sys.exit(0 if selftest(c) else 1)

    a = defaults(core_pop_k=args.core_pop_k, noncore_pop_k=args.noncore_pop_k, states=args.states,
                 mil=args.mil, civ=args.civ, dock=args.dock, cg=args.cg, major=args.major,
                 war=args.war, mob=not args.no_mob, strain_on=not args.no_strain,
                 strain_cap=args.strain_cap, core_bonus=args.core_bonus,
                 noncore_bonus=args.noncore_bonus, pop_bonus=args.pop_bonus,
                 factory_bonus=args.factory_bonus, limit_bonus=args.limit_bonus)

    if args.sweep_mil:
        print(f"{'mil':>6} {'strain':>7} {'script':>8} {'capped':>8} {'log':>8} {'no-strain':>10}")
        for m in (float(x) for x in args.sweep_mil.split(",")):
            row = dict(a, mil=m)
            r = {mode: calc_capacity(c, row, mode) for mode in ("script", "capped", "log")}
            off = calc_capacity(c, dict(row, strain_on=False))
            print(f"{m:6.0f} {r['script']['strain']:7.2f} {r['script']['cap']:8d} "
                  f"{r['capped']['cap']:8d} {r['log']['cap']:8d} {off['cap']:10d}")
        return

    r = calc_capacity(c, a, args.strain_mode)
    print(f"Base units (pop + states) : {r['base']:.1f}")
    print(f"Factory weight            : {r['F']:.1f}")
    print(f"Industrialized factor     : x{r['industry']:.2f}")
    print(f"Industrial efficiency     : {r['eff']*100:.2f}%")
    print(f"Strain factor (tooltip)   : {r['strain']:.2f}   divisor used: {r['divisor']:.2f} ({args.strain_mode})")
    print(f"CAPACITY                  : {r['cap']}")
    if args.load is not None:
        print(f"Load / capacity           : {args.load:.0f}/{r['cap']} = {args.load / r['cap']:.2f}")


if __name__ == "__main__":
    main()
