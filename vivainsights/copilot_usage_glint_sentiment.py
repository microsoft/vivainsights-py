"""Compare Glint survey responses across Copilot usage segments."""

import warnings
from math import exp, log, sqrt
from numbers import Integral

import numpy as np
import pandas as pd

from .identify_usage_segments import identify_usage_segments


_SEGMENTS = ("Non-user", "Low User", "Novice User", "Habitual User", "Power User")


def _select(data, keys, value):
    columns = keys + [value]
    if value in keys or not data.columns.is_unique or not set(columns) <= set(data.columns):
        raise ValueError(f"Expected distinct columns: {columns}")
    frame = data[columns].copy()
    if frame[keys].isna().any().any() or frame[keys].isin([""]).any().any():
        raise ValueError(f"Missing values in keys: {keys}")
    return frame


def _snapshot(usage, metric, survey_date):
    panel = _select(usage, ["PersonId", "MetricDate"], metric)
    date = pd.Timestamp(survey_date)
    if pd.isna(date) or date.tz is not None:
        raise ValueError("Provide a timezone-naive survey_date.")
    dates = pd.to_datetime(panel["MetricDate"]).dt.normalize()
    if dates.dt.tz is not None or dates.isna().any() or dates.dt.weekday.nunique() != 1:
        raise ValueError("MetricDate must contain weekly starts on one weekday without timezones.")
    # Exclude the week containing the survey, even if it has a partial observation.
    end = date.normalize() - pd.Timedelta(days=(date.weekday() - dates.iloc[0].weekday()) % 7)
    panel["MetricDate"] = dates
    panel = panel.loc[(dates >= end - pd.Timedelta(weeks=12)) & (dates < end)].copy()
    if panel.duplicated(["PersonId", "MetricDate"]).any():
        raise ValueError("Expected one usage row per person and week.")
    actions = pd.to_numeric(panel[metric], errors="raise").astype(float)
    if ((actions < 0) | (actions % 1 != 0) & actions.notna()).any():
        raise ValueError("Weekly actions must be finite non-negative integers.")
    panel[metric] = actions
    complete = panel.groupby("PersonId", observed=True)[metric].transform("count") == 12
    if not complete.any():
        raise ValueError("No complete 12-week usage histories before survey_date.")
    segments = identify_usage_segments(panel.loc[complete].copy(), metric=metric)
    latest = segments["MetricDate"] == end - pd.Timedelta(weeks=1)
    return segments.loc[latest, ["PersonId", "UsageSegments_12w"]].rename(
        columns={"UsageSegments_12w": "Segment"}
    )


def _compare(group, baseline):
    cells = np.array([group.fav, group.unfav, baseline.fav, baseline.unfav], dtype=float)
    if cells.min() == 0:
        cells += 0.5
    a, b, c, d = cells
    ratio = a * d / (b * c)
    margin = 1.96 * sqrt(sum(1 / cells))
    return ratio, exp(log(ratio) - margin), exp(log(ratio) + margin)


def copilot_usage_glint_sentiment(
    usage, survey, survey_date, metric, *, reference="Non-user", min_group_size=5,
    item_options=5, favourable_min=4, unfavourable_max=2
):
    """Compare Glint scores and odds of favourable responses by usage segment.

    Parameters
    ----------
    usage : pandas.DataFrame
        One row per eligible person and week with ``PersonId``, ``MetricDate``
        (week start) and the chosen action count. Supply the licensed cohort
        including observed zero weeks. Missing weeks or counts exclude a person.
    survey : pandas.DataFrame
        One wave with ``PersonId``, ``Glint_Item`` and ``Score``. Supply one
        response per person and item. Missing scores are omitted.
    survey_date : date or str
        Survey reference date (ISO date recommended). The 12 complete weeks
        before its week determine each person's segment. Dates must be local
        and timezone-naive. Use the opening date to avoid response overlap.
    metric : str
        Explicit weekly action count column. Only this column is used.
    reference : str, default "Non-user"
        Fixed denominator segment from ``identify_usage_segments``.
    min_group_size : int, default 5
        Minimum respondents per item and segment, applied separately to all
        valid scores and to non-neutral scores. Increase for stricter policies.
    item_options : int, default 5
        Highest score on a common integer scale starting at 1.
    favourable_min, unfavourable_max : int
        Inclusive cut-offs (defaults 4 and 2). Set both for other scales.

    Returns
    -------
    pandas.DataFrame
        One row per eligible item and segment with respondent count ``n``,
        ``MeanScore`` rescaled to 0-100 including neutrals, and ``NonNeutralN``
        where reportable. ``OddsRatio`` compares favourable to unfavourable
        odds against ``Reference`` for the same item. ``Lower95`` and
        ``Upper95`` are approximate log-Wald confidence limits. A zero cell
        adds 0.5 to all four counts. Comparisons are missing for the reference
        itself or if either non-neutral group is absent or suppressed.
        No rows are returned if all groups are suppressed. These unadjusted
        associations do not establish causality.
    """
    if reference not in _SEGMENTS:
        raise ValueError(f"Choose a reference from {_SEGMENTS}.")
    if not isinstance(min_group_size, Integral) or min_group_size < 5:
        raise ValueError("min_group_size must be an integer of at least 5.")
    scale = (unfavourable_max, favourable_min, item_options)
    if not all(isinstance(x, Integral) for x in scale) or not (
        1 <= unfavourable_max < favourable_min <= item_options
    ):
        raise ValueError("Require integer cut-offs 1 <= unfavourable_max < favourable_min <= item_options.")

    keys = ["PersonId", "Glint_Item"]
    responses = _select(survey, keys, "Score")
    if responses.duplicated(keys).any():
        raise ValueError("Expected one survey row per person and item.")
    responses = responses.dropna(subset=["Score"]).copy()
    scores = pd.to_numeric(responses["Score"], errors="raise").astype(float)
    if not (scores.between(1, item_options) & (scores % 1 == 0)).all():
        raise ValueError("Score must be an integer between 1 and item_options.")
    responses["Score"] = (scores - 1) * 100 / (item_options - 1)
    responses["fav"] = scores >= favourable_min
    responses["unfav"] = scores <= unfavourable_max
    snapshot = _snapshot(usage, metric, survey_date)
    matched = responses.merge(snapshot, on="PersonId", validate="many_to_one")
    if matched.empty:
        raise ValueError("No valid responses matched complete usage histories.")
    if len(matched) < len(responses):
        warnings.warn("Excluded respondents without a matching complete 12-week history.", stacklevel=2)

    summary = matched.groupby(["Glint_Item", "Segment"], observed=True).agg(
        n=("Score", "size"), MeanScore=("Score", "mean"),
        fav=("fav", "sum"), unfav=("unfav", "sum")
    )
    summary = summary.loc[summary["n"] >= min_group_size].copy()
    counts = summary["fav"] + summary["unfav"]
    summary["NonNeutralN"] = counts.where(counts >= min_group_size)
    summary["Reference"] = reference
    estimates = ["OddsRatio", "Lower95", "Upper95"]
    summary[estimates] = np.nan
    eligible = summary.dropna(subset=["NonNeutralN"])
    for (item, segment), row in eligible.iterrows():
        if segment != reference and (item, reference) in eligible.index:
            summary.loc[(item, segment), estimates] = _compare(row, eligible.loc[(item, reference)])
    return summary.drop(columns=["fav", "unfav"]).reset_index()
