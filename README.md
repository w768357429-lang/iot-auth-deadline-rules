# Deadline rules for lightweight authentication handshakes — code and data

This repository is the code-and-data companion to the letter *"Deadline Rules for
Lightweight Authentication Handshakes on Constrained Wireless Links"*. It
regenerates every figure and every table of the letter from the aggregate CSV
files that are bundled here, and those CSVs in turn can be regenerated from the
simulator.

There is no new mechanism in the paper; the contribution is a set of design
rules for sizing the application retransmission timer of a lightweight
authentication handshake, together with an analytic model and a packet-level
ns-3 cross-check. The repository therefore contains only the model, the
simulator, the analysis scripts and the results they produce.

## Layout

```
code/                 analytic model, simulator and table/figure scripts
results/              aggregate CSV files produced by the simulator
figures/              output directory for the four figures (regenerated, not kept)
ns3-validation/       ns-3.37 program, runner scripts and aggregated ns-3 results
ns3-validation/results/   41 aggregated CSVs, plus the 125 per-seed CSVs of the RTO sweep
```

## Requirements

- Python 3.9 or newer; the only third-party dependency is `matplotlib`
  (see `requirements.txt`). Everything else is the standard library.
  The environment used for the numbers in the letter was CPython 3.13 with
  matplotlib 3.11 on Windows; figure byte sizes are the same on that version.
- ns-3.37 (optional) if you want to re-run the packet-level validation;
  the aggregated CSVs of those runs are already in `ns3-validation/results/`,
  so the figures can be reproduced without ns-3.

## Quick start

```bash
pip install -r requirements.txt

python code/make_figures.py     # writes figures/fig1..fig4 .pdf and .png
python code/scheme_table.py     # Table 1 (message structures)
python code/rto_bound_new.py    # Table 5 (timer bound across links)
python code/rto_margin.py       # Table 4 (where the timer stops amplifying)
python code/tail_clusters.py    # the cluster-centre spacing used by Rule 2
```

`code/make_figures.py` runs off `results/` and `ns3-validation/results/` only.
On the machine where the letter was prepared it regenerates the four figure
PDFs at exactly the same byte sizes as the ones embedded in the letter; the
files differ only in the creation timestamp that matplotlib writes into the
PDF header, so a hash comparison will not match while the drawing does.

## Which script produces which item

| Item in the letter | Script | Reads |
|---|---|---|
| Fig. 1 (cryptography vs channel time) | `code/make_figures.py` | `results/sweep_agg.csv` |
| Fig. 2 (miss probability vs loss, retry on/off) | `code/make_figures.py` | `results/sweep_agg*.csv`, `results/matched_mean_agg.csv` |
| Fig. 3 (RTO sweep and pq-2r amplification) | `code/make_figures.py` | `results/rto_agg.csv`, `results/ns3_rto_scan_pq.csv` |
| Fig. 4 (analytic vs ns-3) | `code/make_figures.py` | `results/sweep_agg.csv`, `ns3-validation/results/ns3_agg_*.csv`, `ns3-validation/results/mm/*.csv` |
| Table 1 (message structures) | `code/scheme_table.py` | `code/params.py` |
| Table 2 (cost decomposition) | `code/scheme_table.py`, `code/analyze.py` | `results/sweep_agg.csv` |
| Table 3 (matched-mean comparison) | `code/run_matched_mean.py`, `code/ci_stats.py` | `results/matched_mean_summary.csv` |
| Table 4 (timer transition) | `code/rto_margin.py` | `ns3-validation/results/ns3_rto_scan_all.csv` |
| Table 5 (link comparison) | `code/rto_bound_new.py` | `code/params.py` |

Every script in `code/` runs on the files bundled here, with no manuscript
source and no path configuration: each CSV in `results/` is the aggregate that
the corresponding script reads, and each figure or table row above can be
traced from the script to that CSV and then, where it matters, to the per-seed
records under `ns3-validation/results/`.

## Re-running the analytic model

```bash
python code/run_sweep.py                # main sweep, middle cost tier
python code/run_sweep.py --mode lo      # lower/upper primitive costs
python code/run_sweep.py --mode hi
python code/run_rto_sweep.py            # RTO sweep at 5 % loss
python code/run_matched_mean.py         # i.i.d. vs correlated at matched mean loss
```

Each point aggregates five seeds (20261211–20261215) and 500 handshakes per
seed; `results/sweep_summary.csv` keeps the per-seed rows and the `*_agg.csv`
files hold the cross-seed mean and standard deviation. Only fixed seed lists and
no wall-clock or hash-randomised state enter the simulator, so the same command
on the same interpreter version returns the same aggregate file.

## Packet-level validation (ns-3.37)

`ns3-validation/lr-wpan-ake.cc` is a stand-alone ns-3 program that drives the
6LoWPAN fragmentation path of `lr-wpan` with the same six message structures
used in the analytic model, and `lr-wpan-ake-ext.cc` adds the burst-loss and
three-hop configurations. Copy either file into `scratch/` of an ns-3.37 tree
and build with `./ns3 build`; `run_ns3.sh` and `run_ns3_ext.sh` show the exact
command lines and seed arguments (both take the ns-3 tree from `$NS3`).

After the runs, the aggregation scripts turn the per-seed CSVs into the
files that are bundled here:

```bash
cd ns3-validation
python analyze_ns3.py     results/ns3_agg_rto0.2.csv    results/ake_rto0.2_s*.csv
python analyze_ns3_ext.py results/ext_agg_h1burst_rto1.0.csv results/ext_h1burst_rto1.0_s*.csv
python analyze_matched.py results/mm
```

`analyze_scan2.py` builds `results/ns3_rto_scan_all.csv`, which is the source of
Table 4. Its input is one CSV per RTO step and seed, `extscan_rto*_s*.csv` (125
files, 12 MB, 25 RTO values × 5 seeds), and those files are bundled here as
well, so the RTO sweep can be re-aggregated rather than only inspected:

```bash
cd ns3-validation && python analyze_scan2.py   # rewrites results/ns3_rto_scan_all.csv
```

Re-running it on the bundled inputs reproduces the bundled
`ns3_rto_scan_all.csv` byte for byte (checked by SHA-256), which is the
reproducibility claim we can support end to end for Table 4.

`ns3-validation/NS3-FINDINGS.md` records what each configuration tested and
what came out, including where the analytic model and the packet-level runs
part company.

## Data conventions

- Times are milliseconds, at 64 MHz Cortex-M4, unless a file says otherwise.
- `miss_0.1_mean` is the fraction of handshakes whose completion time exceeded
  the 100 ms deadline.
- `mac_retries` is the number of *retransmissions* allowed at the link layer:
  `3` is the IEEE 802.15.4 default used in the letter, `0` disables link-layer
  retry so that only the application timer remains.
- Loss is either i.i.d. per frame or Gilbert–Elliott with
  `p_gb = 0.15`, `p_bg = 0.30`, `p_good = 0.01` and `p_bad` in {0.58, 0.70}.

## Licence and contact

Dual-licensed: MIT for the code under `code/` and `ns3-validation/`, and
CC BY 4.0 for the data and result files under `results/` and
`ns3-validation/results/`. See `LICENSE.md`.

Correspondence: Bingli Hu, School of Economics and Management, Jiujiang
Polytechnic University of Science and Technology, hubingli@jjput.edu.cn.
