"""Model item-level Glint odds across stable HR groups."""

import warnings
from numbers import Integral

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import linprog
from scipy.sparse import csr_matrix, hstack, vstack
from statsmodels.miscmodels.ordinal_model import OrderedModel
from statsmodels.tools.sm_exceptions import PerfectSeparationError
from statsmodels.discrete.discrete_model import Logit


_RESULT_COLUMNS = [
    "Item", "Group", "Reference", "n", "ReferenceN", "MeanScore",
    "ReferenceMeanScore", "OddsRatio", "CILower", "CIUpper", "p",
    "Method", "Adjustment", "Converged",
]


def _ordered_groups(series):
    observed = list(pd.unique(series))
    if isinstance(series.dtype, pd.CategoricalDtype):
        return [value for value in series.cat.categories if value in observed]
    try:
        return sorted(observed)
    except TypeError:
        return sorted(observed, key=lambda value: (type(value).__name__, str(value)))


def _validate_data(data, hrvar, item, score, controls):
    if not isinstance(data, pd.DataFrame) or data.empty:
        raise ValueError("data must be a non-empty pandas DataFrame.")
    if not data.columns.is_unique:
        raise ValueError("data must have unique column names.")
    if not all(isinstance(name, str) and name for name in (hrvar, item, score)):
        raise ValueError("hrvar, item, and score must be non-empty column names.")
    if controls is None:
        controls = []
    elif not isinstance(controls, (list, tuple)):
        raise ValueError("controls must be None or a list/tuple of column names.")
    if any(not isinstance(name, str) or not name for name in controls):
        raise ValueError("Every control must be a non-empty column name.")
    if len(set(controls)) != len(controls):
        raise ValueError("controls must not contain duplicates.")
    required = ["PersonId", hrvar, item, score] + list(controls)
    if len(set(required)) != len(required):
        raise ValueError("PersonId, hrvar, item, score, and controls must be distinct columns.")
    missing = [name for name in required if name not in data.columns]
    if missing:
        raise ValueError("Missing required columns: {}.".format(", ".join(missing)))

    frame = data[required].copy().reset_index(drop=True)
    keys = frame[["PersonId", hrvar, item]]
    if keys.isna().any().any() or keys.isin([""]).any().any():
        raise ValueError("PersonId, hrvar, and item cannot contain missing values.")
    if frame.duplicated(["PersonId", item]).any():
        raise ValueError("Expected one response per person and item.")
    if frame.groupby("PersonId", observed=True)[hrvar].nunique(dropna=False).gt(1).any():
        raise ValueError("Each PersonId must have one stable {} group.".format(hrvar))
    return frame, list(controls)


def _score_values(frame, score, item_options):
    raw = pd.to_numeric(frame[score], errors="raise").astype(float)
    present = raw.dropna()
    if not np.isfinite(present.to_numpy(dtype=float)).all():
        raise ValueError("Score values must be finite.")
    values = present.to_numpy(dtype=float)
    if item_options == 2:
        if values.size and (values == 1).all():
            raise ValueError("Only score 1 observed. Binary encoding is ambiguous between 0/1 and 1/2.")
        if np.isin(values, [0, 1]).all() and (values == 0).any():
            return raw, 0, 1
        if np.isin(values, [1, 2]).all():
            return raw, 1, 2
        raise ValueError("For item_options=2, Score must use either 0/1 or 1/2.")
    if not ((values >= 1) & (values <= item_options) & (values % 1 == 0)).all():
        raise ValueError("Score must be an integer between 1 and item_options.")
    return raw, 1, item_options


def _design(frame, controls, method, hrvar, groups):
    parts = [pd.DataFrame({
        "group_{}".format(i): frame[hrvar].eq(group).astype(float)
        for i, group in enumerate(groups)
    })]
    for name in controls:
        column = frame[name]
        if pd.api.types.is_numeric_dtype(column):
            part = pd.to_numeric(column, errors="raise").astype(float).to_frame(name)
            if not np.isfinite(part.to_numpy()).all():
                raise ValueError("Numeric control '{}' must contain finite values.".format(name))
        else:
            observed = column.astype("category").cat.remove_unused_categories()
            part = pd.get_dummies(observed, prefix=name, drop_first=True)
            part = part.astype(float)
        if part.shape[1]:
            parts.append(part)
    design = pd.concat(parts, axis=1)
    if design.columns.duplicated().any():
        raise ValueError("Control columns generate duplicate model terms.")
    if method == "binary":
        design.insert(0, "__intercept__", 1.0)
    if np.linalg.matrix_rank(design.to_numpy(dtype=float)) < design.shape[1]:
        raise ValueError("Model design is rank deficient; remove collinear or constant controls.")
    return design


def _fit_model(outcome, design, method, confidence_level, item_label, n_groups):
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            if method == "binary":
                model = Logit(outcome, design)
            else:
                model = OrderedModel(outcome.astype(int), design, distr="logit")
            result = model.fit(
                disp=False,
                maxiter=500,
                method="bfgs" if method == "proportional_odds" else "newton",
            )
    except (PerfectSeparationError, np.linalg.LinAlgError, ValueError, FloatingPointError) as error:
        raise RuntimeError(
            f"Model fit failed for item {item_label!r}. No alternative model was substituted."
        ) from error

    if any("perfect separation" in str(w.message).lower() for w in caught):
        raise RuntimeError(
            f"Perfect separation for item {item_label!r}."
        )
    converged = bool(getattr(result, "mle_retvals", {}).get("converged", True))
    if not converged:
        warnings.warn(f"Model did not converge for item {item_label!r}.", stacklevel=3)
        return [(np.nan, np.nan, np.nan, np.nan, False)] * n_groups

    terms = [f"group_{i}" for i in range(n_groups)]
    interval = result.conf_int(alpha=1.0 - confidence_level).loc[terms]
    with np.errstate(over="ignore"):
        odds = np.exp(np.column_stack([result.params.loc[terms], interval]))
    p_values = result.pvalues.loc[terms].to_numpy()
    if not np.isfinite(odds).all() or (odds <= 0).any() or not np.isfinite(p_values).all():
        raise RuntimeError(f"Unreliable estimates for item {item_label!r}. Check for separation.")
    return [(*values, p, True) for values, p in zip(odds, p_values)]


def _summary(frame, item, hrvar, minimum, maximum, cutoff, min_group_size):
    grouped = frame.groupby([item, hrvar], observed=True, sort=False)["__score_numeric__"]
    result = grouped.agg(["size", "mean"])
    result.index.names = ["Item", "Group"]
    result = result.rename(columns={"size": "n", "mean": "MeanScore"})
    result["MeanScore"] = (result["MeanScore"] - minimum) * 100 / (maximum - minimum)
    if cutoff is not None:
        result["FavourablePct"] = grouped.agg(lambda x: x.ge(cutoff).mean() * 100).to_numpy()
    result = result.loc[result["n"] >= min_group_size].reset_index()
    for name in ("Item", "Group"):
        if isinstance(result[name].dtype, pd.CategoricalDtype):
            result[name] = result[name].cat.remove_unused_categories()
    return result


def _check_separation(grouped, method, item):
    ranges = grouped["__outcome__"].agg(["min", "max"]).sort_values(["min", "max"])
    if method == "binary":
        if ranges["min"].eq(ranges["max"]).any():
            raise RuntimeError(f"Perfect separation or no variation for item {item!r}.")
    else:
        # A cut separating whole groups can give an unbounded coefficient
        # even when the ordinal optimiser reports convergence.
        previous_high = ranges["max"].cummax().shift()
        if ranges["min"].ge(previous_high).any():
            raise RuntimeError(f"Ordinal separation or no variation for item {item!r}.")


def _check_adjusted_separation(design, outcome, item):
    """Look for a separating direction involving any combination of controls."""
    x = design.drop(columns=["__intercept__"], errors="ignore").to_numpy(dtype=float)
    x = x - x.mean(axis=0)
    x /= np.maximum(np.abs(x).max(axis=0), 1e-12)
    levels, y = np.unique(outcome, return_inverse=True)
    cuts = len(levels) - 1
    # Each linear predictor must stay above its lower cut and below its
    # upper cut. A direction improving any margin without worsening the
    # others makes the unpenalised likelihood's optimum unattainable.
    blocks = []
    for sign, boundary in ((1, y - 1), (-1, y)):
        mask = (boundary >= 0) & (boundary < cuts)
        n = int(mask.sum())
        indicators = csr_matrix((np.ones(n), (np.arange(n), boundary[mask])), shape=(n, cuts))
        blocks.append(sign * hstack([csr_matrix(x[mask]), -indicators]))
    margins = vstack(blocks, format="csr")
    total = np.asarray(margins.sum(axis=0)).ravel()
    test = linprog(-total, A_ub=-margins, b_ub=np.zeros(margins.shape[0]),
                   bounds=(-1, 1), method="highs")
    if not test.success:
        raise RuntimeError(f"Could not check adjusted separation for item {item!r}.")
    if test.fun < -1e-6:
        raise RuntimeError(f"Separation in the adjusted model for item {item!r}.")


def _forest_plot(table, confidence_level):
    fig, ax = plt.subplots(figsize=(9, max(3.5, 0.42 * max(len(table), 1))))
    if table.empty:
        ax.text(0.5, 0.5, "No reportable comparisons", ha="center", va="center",
                transform=ax.transAxes)
        ax.set_axis_off()
        return fig
    labels = ["{}: {}".format(row.Item, row.Group) for row in table.itertuples()]
    positions = np.arange(len(table))
    valid = table["Converged"] & table["OddsRatio"].notna()
    ax.axvline(1.0, color="gray", linestyle="--", linewidth=1)
    if valid.any():
        selected = table.loc[valid]
        y = positions[valid.to_numpy()]
        ax.errorbar(
            selected["OddsRatio"], y,
            xerr=np.vstack([
                selected["OddsRatio"] - selected["CILower"],
                selected["CIUpper"] - selected["OddsRatio"],
            ]),
            fmt="o", color="#0078d4", ecolor="#605e5c", capsize=3,
        )
    ax.set_xscale("log")
    ax.set_yticks(positions)
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlabel("Odds ratio (log scale)")
    ax.set_title("Glint odds relative to {} ({:.0%} CI)".format(table.Reference.iloc[0], confidence_level))
    fig.tight_layout()
    return fig


def analyze_glint_odds(
    data, hrvar, reference, item="Glint_Item", score="Score", item_options=5,
    method="auto", favourable_min=None, unfavourable_max=None, controls=None,
    min_group_size=5, confidence_level=0.95, return_type="table"
):
    """Compare Glint item response odds across stable groups in one survey wave.

    Each input row is one person/item response. The wave must already be joined
    to the requested HR group; every person must retain one group across items.
    No date window, usage segmentation, or person-level deduplication is done.

    ``method="auto"`` uses binary logistic regression for a two-point scale
    (either 0/1 or 1/2) and proportional-odds logistic regression for an ordered
    1..K scale. ``method="binary"`` models favourable versus unfavourable
    responses and excludes neutral responses; for scales with more than two
    options, both inclusive cut-offs must be supplied.
    ``method="proportional_odds"`` retains every valid score. One model per
    item compares all eligible groups with ``reference``. Numeric and
    categorical controls are adjusted for by complete-case model fits.

    Groups with fewer than ``min_group_size`` complete model cases are
    suppressed, including the reference group. Model fit failures and perfect
    separation raise an error; a non-converged fit is returned with missing
    inferential estimates and ``Converged=False`` rather than switching models.

    Parameters
    ----------
    data : pandas.DataFrame
        One prejoined wave with ``PersonId``, ``hrvar``, item and score columns.
    hrvar : str
        Stable group column, such as ``"Organization"``.
    reference : object
        Existing ``hrvar`` value used as the comparison baseline.
    item, score : str, default "Glint_Item", "Score"
        Columns containing item identifiers and numeric ordinal responses.
    item_options : int, default 5
        Declared number of scale options. A two-option scale accepts 0/1 or 1/2;
        a wave containing only 1 is ambiguous and rejected. All larger scales
        use integer scores 1 through ``item_options``.
    method : {"auto", "binary", "proportional_odds"}, default "auto"
        Model family. ``auto`` selects binary only for ``item_options=2``.
    favourable_min, unfavourable_max : int, optional
        Inclusive binary cut-offs. Required together for binary models on
        scales with more than two options.
    controls : list of str, optional
        Numeric or categorical adjustment columns. Rows missing a score or
        adjustment value are excluded from that item/group model.
    min_group_size : int, default 5
        Minimum complete cases required in both comparison and reference groups.
    confidence_level : float, default 0.95
        Two-sided confidence level for the model coefficient interval.
    return_type : {"table", "plot", "summary"}, default "table"
        Return comparisons, a log-scale forest plot or descriptive statistics.
        Summary uses all valid responses including neutrals, before exclusions
        for controls. FavourablePct uses all valid scores as the denominator
        and is shown for binary models and the five-point default (4 or 5).

    Returns
    -------
    pandas.DataFrame or matplotlib.figure.Figure
        One row per reportable item/group comparison. The table includes group
        and reference sample sizes, mean scores on a 0-100 scale for the model
        sample, odds ratio, interval, unadjusted p-value (no multiplicity
        correction), model, adjustment, and convergence status. Odds ratios
        above one indicate higher odds of a favourable or higher response.

    Examples
    --------
    >>> import pandas as pd
    >>> import vivainsights as vi
    >>> wave = pd.DataFrame({
    ...     "PersonId": range(20),
    ...     "Organization": ["A"] * 10 + ["B"] * 10,
    ...     "Glint_Item": ["Trust"] * 20,
    ...     "Score": [1, 2, 2, 3, 4] * 2 + [2, 3, 4, 4, 5] * 2,
    ... })
    >>> result = vi.analyze_glint_odds(wave, "Organization", reference="A")
    >>> result["Group"].tolist()
    ['B']
    """
    if not isinstance(item_options, Integral) or isinstance(item_options, bool) or item_options < 2:
        raise ValueError("item_options must be an integer of at least 2.")
    if method not in ("auto", "binary", "proportional_odds"):
        raise ValueError("method must be 'auto', 'binary', or 'proportional_odds'.")
    if not isinstance(min_group_size, Integral) or isinstance(min_group_size, bool) or min_group_size < 5:
        raise ValueError("min_group_size must be an integer of at least 5.")
    if (
        not isinstance(confidence_level, (int, float, np.number))
        or isinstance(confidence_level, bool)
        or not np.isfinite(confidence_level)
        or not 0 < confidence_level < 1
    ):
        raise ValueError("confidence_level must be strictly between 0 and 1.")
    if return_type not in ("table", "plot", "summary"):
        raise ValueError("return_type must be 'table', 'plot' or 'summary'.")
    frame, controls = _validate_data(data, hrvar, item, score, controls)
    if set(frame.columns).intersection({"__score_numeric__", "__outcome__", "__score_100__"}):
        raise ValueError("Rename columns that overlap with internal model fields.")
    raw_scores, minimum, maximum = _score_values(frame, score, item_options)
    frame["__score_numeric__"] = raw_scores
    if not frame[hrvar].eq(reference).any():
        raise ValueError("reference {!r} is not an observed {} group.".format(reference, hrvar))

    if method == "auto":
        selected_method = "binary" if item_options == 2 else "proportional_odds"
    else:
        selected_method = method
    if selected_method == "proportional_odds" and item_options == 2:
        raise ValueError("Use binary or auto for a two-point scale.")
    binary_cutoffs = None
    if selected_method == "binary":
        if item_options == 2:
            if favourable_min is not None or unfavourable_max is not None:
                raise ValueError("A binary scale does not require cut-offs.")
            binary_cutoffs = (maximum, minimum)
        elif favourable_min is None or unfavourable_max is None:
            raise ValueError(
                "Binary models on Likert scales require both favourable_min and unfavourable_max."
            )
        else:
            if not all(isinstance(value, Integral) and not isinstance(value, bool)
                       for value in (favourable_min, unfavourable_max)):
                raise ValueError("Binary cut-offs must be integers.")
            if not 1 <= unfavourable_max < favourable_min <= item_options:
                raise ValueError("Require 1 <= unfavourable_max < favourable_min <= item_options.")
            binary_cutoffs = (favourable_min, unfavourable_max)
    elif favourable_min is not None or unfavourable_max is not None:
        raise ValueError("favourable_min and unfavourable_max are only used by method='binary'.")

    frame = frame.dropna(subset=["__score_numeric__"]).copy()
    if return_type == "summary":
        cutoff = binary_cutoffs[0] if binary_cutoffs else (4 if item_options == 5 else None)
        return _summary(frame, item, hrvar, minimum, maximum, cutoff, min_group_size)
    if selected_method == "binary":
        favourable, unfavourable = binary_cutoffs
        frame["__outcome__"] = np.where(
            frame["__score_numeric__"] >= favourable, 1,
            np.where(frame["__score_numeric__"] <= unfavourable, 0, np.nan),
        )
    else:
        frame["__outcome__"] = frame["__score_numeric__"]
    frame["__score_100__"] = (
        (frame["__score_numeric__"] - minimum) * 100.0 / (maximum - minimum)
    )
    frame = frame.dropna(subset=["__outcome__"] + controls)
    rows = []
    adjustment = ", ".join(controls) if controls else "None"
    for item_value, item_frame in frame.groupby(item, sort=False, observed=True):
        counts = item_frame[hrvar].value_counts()
        if counts.get(reference, 0) < min_group_size:
            continue
        sample = item_frame.loc[item_frame[hrvar].isin(counts[counts >= min_group_size].index)]
        groups = [g for g in _ordered_groups(sample[hrvar]) if g != reference]
        if not groups:
            continue
        grouped = sample.groupby(hrvar, observed=True)
        _check_separation(grouped, selected_method, item_value)
        design = _design(sample, controls, selected_method, hrvar, groups)
        if controls:
            _check_adjusted_separation(design, sample["__outcome__"], item_value)
        estimates = _fit_model(sample["__outcome__"], design, selected_method,
                               confidence_level, item_value, len(groups))
        means = grouped["__score_100__"].mean()
        for group_value, estimate in zip(groups, estimates):
            odds_ratio, lower, upper, p_value, converged = estimate
            rows.append({
                "Item": item_value,
                "Group": group_value,
                "Reference": reference,
                "n": counts[group_value],
                "ReferenceN": counts[reference],
                "MeanScore": means[group_value],
                "ReferenceMeanScore": means[reference],
                "OddsRatio": odds_ratio,
                "CILower": lower,
                "CIUpper": upper,
                "p": p_value,
                "Method": selected_method,
                "Adjustment": adjustment,
                "Converged": converged,
            })
    table = pd.DataFrame(rows, columns=_RESULT_COLUMNS)
    if return_type == "table":
        return table
    return _forest_plot(table, confidence_level)
