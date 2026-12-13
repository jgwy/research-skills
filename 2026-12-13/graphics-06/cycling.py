"""Draw electrochemical profiles and cycling performance from tidy measured data."""
import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path


def number(value):
    if value is None or not str(value).strip():
        return None
    result = float(value)
    if not math.isfinite(result):
        return None
    return result


def summarize(rows, spec):
    capacities = defaultdict(dict)
    profiles = defaultdict(list)
    seen = {}
    completeness = {}
    for row in rows:
        key = (row["cell"], int(row["cycle"]))
        branch = row["branch"].strip().lower()
        if branch not in {"charge", "discharge", "rest"}:
            raise ValueError(f"Unknown branch {branch!r}; map source step codes first")
        capacity = number(row.get("capacity"))
        mode = spec.get("capacity_convention", "positive")
        if mode == "magnitude" and capacity is not None:
            capacity = abs(capacity)
        elif mode != "positive" and mode != "magnitude":
            raise ValueError("Choose positive or magnitude capacity convention")
        if capacity is not None and capacity < 0:
            raise ValueError("Negative capacity: check the source sign convention")
        previous = seen.get(key[0])
        seen[key[0]] = (key[1], branch, row.get("block"))
        if branch == "rest":
            continue
        capacities.setdefault(key, {})
        voltage = number(row.get("voltage"))
        series = profiles[key, branch]
        new_segment = previous != (key[1], branch, row.get("block"))
        if new_segment or not series or (series[-1] and (capacity is None or voltage is None)):
            series.append([])
        flag = (row.get("branch_complete") or "").strip().lower()
        if flag:
            if flag not in {"true", "false"}:
                raise ValueError("branch_complete requires true, false or an empty field")
            completeness[key, branch] = flag == "true"
        if capacity is not None:
            capacities[key][branch] = capacity
            if voltage is not None:
                series[-1].append((capacity, voltage))

    indices = sorted(capacities)
    refs = spec.get("reference_cycles", {})
    summary = []
    for cell, cycle in indices:
        cap = {branch: capacity for branch, capacity in capacities[cell, cycle].items()
               if completeness.get(((cell, cycle), branch), True)}
        qch, qdis = cap.get("charge"), cap.get("discharge")
        ref_cycle = refs.get(cell)
        retention_branch = spec.get("retention_branch", "discharge")
        retained = cap.get(retention_branch)
        qref = capacities.get((cell, ref_cycle), {}).get(retention_branch)
        if not completeness.get(((cell, ref_cycle), retention_branch), True):
            qref = None
        numerator, denominator = (qdis, qch) if spec.get("ce_convention", "discharge/charge") == "discharge/charge" else (qch, qdis)
        incomplete = [b for b in ("charge", "discharge") if completeness.get(((cell, cycle), b)) is False]
        summary.append(dict(cell=cell, cycle=cycle, charge=qch, discharge=qdis, incomplete_branches="|".join(incomplete),
                            efficiency_pct=100*numerator/denominator if numerator is not None and denominator else None,
                            reference_cycle=ref_cycle,
                            retention_pct=100*retained/qref if retained is not None and qref else None))
    return profiles, summary


def plot(spec, profiles, summary, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    plt.rcParams.update({"svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42})
    panels = spec.get("panels", ["profiles", "performance"])
    fig, axes = plt.subplots(1, len(panels), squeeze=False, figsize=spec.get("inches", [4.4*len(panels), 3.6]),
                             constrained_layout=True)
    cap_label = spec["capacity_label"]
    for panel, ax in zip(panels, axes.flat):
        if panel == "profiles":
            selected = spec.get("profile_cycles", {})
            assigned_colors = dict(spec.get("profile_colors", {}))
            for ((cell, cycle), branch), segments in profiles.items():
                if selected and cycle not in selected.get(cell, []):
                    continue
                style = "-" if branch == "charge" else "--"
                line = None
                for segment in filter(bool, segments):
                    x, y = zip(*segment)
                    color = (spec.get("branch_colors",{}).get(f"cycle{cycle}_{branch}") or spec.get("branch_colors",{}).get(f"{cell}/{cycle}/{branch}") or assigned_colors.get(f"{cell}/{cycle}")
                             if line is None else line.get_color())
                    line, = ax.plot(x, y, style, c=color, lw=1.1, marker="o",ms=3.5,
                                    label=f"{cell}, {cycle}, {branch}" if line is None else "_nolegend_")
                    assigned_colors[f"{cell}/{cycle}"] = line.get_color()
            ax.set(xlabel=cap_label, ylabel=spec.get("voltage_label", "Voltage (V)"))
        elif panel=="percentages":
            for cell in sorted({r['cell'] for r in summary}):
                group=[z for z in summary if z['cell']==cell]
                for name,symbol in [('retention','o'),('efficiency','s')]:
                    points=[(z['cycle'],z[name+'_pct']) for z in group if z[name+'_pct'] is not None]
                    if points:
                        x,y=zip(*points);color=spec.get('metric_colors',{}).get(name)
                        caption=f"{name.title()}"+(f" ({spec['ce_convention']})" if name=='efficiency' else "")
                        if len({r['cell'] for r in summary})>1:caption=f'{cell}: '+caption
                        ax.plot(x,y,linestyle='none',marker=symbol,color=color,ms=4.5,label=caption)
            ax.set(xlabel='Cycle number',ylabel='Retention / efficiency (%)')
            if spec.get('panel_notes'):
                brief='; '.join(msg.replace(' (Cell)','').replace(' or missing endpoint','') for msg in spec['panel_notes'][:3])
                ax.set_title(brief.replace('; ','\n'),fontsize=7)
        elif panel in {"performance", "retention", "efficiency"}:
            metric = {"performance": spec.get("performance_branch", "discharge"),
                      "retention": "retention_pct", "efficiency": "efficiency_pct"}[panel]
            cells = sorted({row["cell"] for row in summary})
            twin = ax.twinx() if panel == "performance" and spec.get("show_efficiency", False) else None
            for cell in cells:
                group = [row for row in summary if row["cell"] == cell]
                # A missing acquisition interval ends the measured trend line.
                samples = []
                for row in group:
                    if samples and row["cycle"] > samples[-1]["cycle"] + 1:
                        samples.append(None)
                    samples.append(row)
                cycles = [row["cycle"] if row else math.nan for row in samples]
                color = spec.get("cell_colors", {}).get(cell)
                line, = ax.plot(cycles, [row[metric] if row else math.nan for row in samples], "o-", ms=3,
                                color=color, lw=1, label=f"{cell}: {metric.replace('_pct', '')}")
                if twin is not None:
                    twin.plot(cycles, [row["efficiency_pct"] if row else math.nan for row in samples], "s--", ms=3, lw=.8,
                              markerfacecolor="none", color=line.get_color(), label=f"{cell}: CE")
            ylabel = {"retention": "Capacity retention (%)", "efficiency": "Coulombic efficiency (%)"}.get(panel, cap_label)
            ax.set(xlabel="Cycle number", ylabel=ylabel)
            ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=5))
            if twin is not None:
                twin.set_ylabel("Coulombic efficiency (%)")
                if "efficiency_ylim" in spec:
                    twin.set_ylim(spec["efficiency_ylim"])
                handles, labels = twin.get_legend_handles_labels()
                h0, l0 = ax.get_legend_handles_labels()
                ax.legend(h0+handles, l0+labels, frameon=False, fontsize=7)
        else:
            raise ValueError(f"Unknown panel {panel}")
        for setter in ["xlim", "ylim"]:
            limits = spec.get(panel + "_" + setter)
            if limits is not None:
                getattr(ax, "set_" + setter)(limits)
        for dim in ("x","y"):
            ticks=spec.get(panel+"_"+dim+"ticks")
            if ticks:getattr(ax,"set_"+dim+"ticks")(ticks)
        ax.tick_params(labelsize=7)
        if ax.get_legend() is None:
            if panel == "profiles" and len(ax.get_legend_handles_labels()[0]) > 2:
                ax.legend(loc="upper center", bbox_to_anchor=(.5,-.18), frameon=False, fontsize=7)
            else:
                ax.legend(frameon=False, fontsize=7)
    fig.savefig(output, dpi=spec.get("dpi", 300))
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["data", "spec", "summary", "figure"]:
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    spec = json.loads(args.spec.read_text())
    if spec.get("ce_convention", "discharge/charge") not in {"charge/discharge", "discharge/charge"}:
        parser.error("Unknown CE convention")
    with args.data.open(encoding="utf-8-sig", newline="") as data:
        profiles, summary = summarize(csv.DictReader(data), spec)
    if not summary:
        parser.error("No usable cycle capacities")
    with args.summary.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    plot(spec, profiles, summary, args.figure)


if __name__ == "__main__":
    main()
