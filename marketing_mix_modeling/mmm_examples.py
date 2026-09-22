"""Worked examples for the Marketing Mix Modeling (MMM) article -- how to
turn raw weekly spend into a model of what's actually driving revenue,
and why a plain regression can get the channel split wrong even when its
overall fit looks great.

Each function mirrors a section of the article. Run this file directly to
reproduce every number and figure quoted in the issue.
"""

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.linear_model import LinearRegression, BayesianRidge

INK = "#14181F"
MUTED = "#6B7480"
RULE = "#DDE2E8"
TREAT = "#B4530A"
CTRL = "#64748B"
SURP = "#0E7C6B"
DEF = "#C0392B"

CHANNELS = ["tv", "search", "social", "email"]
CHANNEL_LABELS = {"tv": "TV", "search": "Search", "social": "Social", "email": "Email"}

# Assumed adstock decay and saturation scale per channel. In practice these
# are estimated from data too (grid search, or given priors in a full
# Bayesian MMM) -- here we treat them as known planning assumptions so we
# can isolate the OLS-vs-Bayesian comparison on the coefficient step.
DECAY = {"tv": 0.50, "search": 0.10, "social": 0.30, "email": 0.05}
K_SATURATION = {"tv": 55_000, "search": 20_000, "social": 9_000, "email": 2_500}


def load_data(path="data/weekly_marketing_data.csv"):
    return pd.read_csv(path)


def load_truth(path="data/true_contributions.csv"):
    return pd.read_csv(path)


def adstock(spend, decay):
    out = np.zeros_like(spend, dtype=float)
    out[0] = spend[0]
    for t in range(1, len(spend)):
        out[t] = spend[t] + decay * out[t - 1]
    return out


def saturate(adstocked, k):
    """Diminishing-returns curve, normalized so the coefficient we fit is
    directly the channel's alpha (max weekly contribution ceiling)."""
    return 1 - np.exp(-adstocked / k)


def build_design_matrix(df, verbose=True):
    """Step 2 & 3 -- adstock each channel's spend, then pass it through a
    saturation curve to get a bounded, diminishing-returns feature."""
    n = len(df)
    t = np.arange(n)

    features = {
        "trend": t / 52.0,
        "season_cos": np.cos(2 * np.pi * t / 52),
        "season_sin": np.sin(2 * np.pi * t / 52),
    }

    for ch in CHANNELS:
        spend = df[f"{ch}_spend"].to_numpy()
        ads = adstock(spend, DECAY[ch])
        sat = saturate(ads, K_SATURATION[ch])
        features[f"{ch}_sat"] = sat

    X = pd.DataFrame(features)

    if verbose:
        corr = np.corrcoef(X["tv_sat"], X["social_sat"])[0, 1]
        print(f"Correlation between TV and Social saturated features: {corr:.2f}")

    return X


def fit_models(X, y, verbose=True):
    """Step 4 -- fit the same design matrix with plain OLS and with
    Bayesian ridge regression, and compare."""
    ols = LinearRegression().fit(X, y)
    bayes = BayesianRidge().fit(X, y)

    if verbose:
        print(f"\nOLS R-squared:      {ols.score(X, y):.3f}")
        print(f"Bayesian R-squared:  {bayes.score(X, y):.3f}")

    return ols, bayes


def compare_channel_contributions(X, ols, bayes, truth_df, verbose=True):
    """Step 5 -- convert each model's coefficients into an average weekly
    dollar contribution per channel, and compare against the true
    (simulated) contribution."""
    bayes_std = np.sqrt(np.diag(bayes.sigma_))
    coef_names = list(X.columns)

    rows = []
    for ch in CHANNELS:
        col = f"{ch}_sat"
        idx = coef_names.index(col)
        mean_feature = X[col].mean()

        ols_contrib = ols.coef_[idx] * mean_feature
        bayes_contrib = bayes.coef_[idx] * mean_feature
        bayes_ci = 1.96 * bayes_std[idx] * mean_feature
        true_contrib = truth_df[f"{ch}_true_contribution"].mean()

        rows.append({
            "channel": CHANNEL_LABELS[ch],
            "true": true_contrib,
            "ols": ols_contrib,
            "bayes": bayes_contrib,
            "bayes_ci": bayes_ci,
        })

    result = pd.DataFrame(rows)

    if verbose:
        print("\n--- Average weekly channel contribution: true vs. estimated ---")
        for _, r in result.iterrows():
            print(f"{r['channel']:<8} true=${r['true']:>8,.0f}   "
                  f"OLS=${r['ols']:>9,.0f}   "
                  f"Bayes=${r['bayes']:>8,.0f} (+/- ${r['bayes_ci']:,.0f})")

    return result


def plot_fit(df, y, ols_pred, bayes_pred, save_path="output/actual_vs_fitted.png"):
    """Fig 1 -- actual weekly revenue vs. both models' fitted values. Both
    models track total revenue closely, which is exactly what makes the
    channel-split problem easy to miss."""
    fig, ax = plt.subplots(figsize=(9.2, 5.2), dpi=200)
    fig.patch.set_facecolor("white")

    weeks = df["week"]
    ax.plot(weeks, y, color=INK, linewidth=1.6, label="Actual revenue", zorder=3)
    ax.plot(weeks, ols_pred, color=DEF, linewidth=1.8, linestyle=(0, (5, 3)),
            label="OLS fitted", zorder=2)
    ax.plot(weeks, bayes_pred, color=SURP, linewidth=1.8, linestyle=(0, (1, 1)),
            label="Bayesian fitted", zorder=2)

    ax.set_xlabel("Week", fontsize=11, color=MUTED)
    ax.set_ylabel("Weekly revenue ($)", fontsize=11, color=MUTED)
    ax.set_title("Both models predict total revenue almost perfectly.\nThat alone tells you nothing about the channel split.",
                fontsize=13, color=INK, fontweight="bold", pad=14)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(RULE)
    ax.spines["bottom"].set_color(RULE)
    ax.tick_params(colors=MUTED, labelsize=10)
    ax.yaxis.set_major_formatter(lambda v, pos: f"${v/1000:.0f}k")
    ax.legend(frameon=False, fontsize=9.5, loc="upper left")
    ax.yaxis.grid(True, color=RULE, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)

    plt.tight_layout()
    plt.savefig(save_path, facecolor="white", bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {save_path}")


def plot_channel_comparison(result, save_path="output/channel_comparison.png"):
    """Fig 2 -- true vs. OLS vs. Bayesian average weekly contribution per
    channel. TV and Social are where OLS falls apart."""
    fig, ax = plt.subplots(figsize=(9.2, 5.4), dpi=200)
    fig.patch.set_facecolor("white")

    channels = result["channel"]
    x = np.arange(len(channels))
    width = 0.26

    ax.bar(x - width, result["true"], width, color=CTRL, label="True contribution", zorder=3)
    ax.bar(x, result["ols"], width, color=DEF, label="OLS estimate", zorder=3)
    ax.bar(x + width, result["bayes"], width, yerr=result["bayes_ci"], capsize=4,
           color=SURP, label="Bayesian estimate (95% interval)", zorder=3)

    ax.axhline(0, color=INK, linewidth=0.8, zorder=2)
    ax.set_xticks(x)
    ax.set_xticklabels(channels, fontsize=11)
    ax.set_ylabel("Avg. weekly contribution ($)", fontsize=11, color=MUTED)
    ax.set_title("TV and Social spend move together -- so plain regression\ncan't tell who deserves the credit. Bayesian keeps both plausible.",
                fontsize=12.5, color=INK, fontweight="bold", pad=14)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(RULE)
    ax.spines["bottom"].set_color(RULE)
    ax.tick_params(colors=MUTED, labelsize=10)
    ax.yaxis.set_major_formatter(lambda v, pos: f"${v/1000:.0f}k")
    ax.legend(frameon=False, fontsize=9.5, loc="upper right")
    ax.yaxis.grid(True, color=RULE, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)

    plt.tight_layout()
    plt.savefig(save_path, facecolor="white", bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {save_path}")


if __name__ == "__main__":
    df = load_data()
    truth_df = load_truth()
    y = df["revenue"].to_numpy()

    print("=" * 70)
    X = build_design_matrix(df)

    print("=" * 70)
    ols, bayes = fit_models(X, y)

    print("=" * 70)
    result = compare_channel_contributions(X, ols, bayes, truth_df)
    result.to_csv("data/channel_comparison.csv", index=False)
    print("\nSaved data/channel_comparison.csv")

    print("=" * 70)
    plot_fit(df, y, ols.predict(X), bayes.predict(X))
    plot_channel_comparison(result)
