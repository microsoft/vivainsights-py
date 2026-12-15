# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
"""
Detect holiday weeks using a selected activity metric.

Returns a list of weeks that appear to be
holiday weeks and optionally an edited dataframe with outliers removed. By
default, missing values are excluded.
"""

__all__ = ['identify_holidayweeks']

from decimal import Decimal
from numbers import Real

import pandas as pd
import matplotlib.pyplot as plt
from vivainsights.us_to_space import us_to_space


def identify_holidayweeks(data: pd.DataFrame, sd=1, return_type="text",
                          figsize: tuple = None, metric="Collaboration_hours"):
    """Detect holiday weeks using a selected activity metric.

    Flags weeks whose average activity falls more than ``sd`` standard
    deviations below the mean of the weekly averages. Rows with a missing
    date or metric value are excluded from the calculation.

    Parameters
    ----------
    data : pandas.DataFrame
        Weekly person query data containing ``MetricDate`` and the
        numeric column named by ``metric``.
    sd : int or float, default 1
        Number of standard deviations below the mean to flag as an
        outlier.  Enter a positive number.
    return_type : str, default "text"
        One of ``"text"``, ``"labelled_data"`` / ``"dirty_data"`` /
        ``"data_dirty"``, ``"cleaned_data"`` / ``"data_cleaned"``,
        ``"holidayweeks_data"``, or ``"plot"``.
    figsize : tuple or None, default None
        Figure size ``(width, height)`` in inches.  Defaults to ``(8, 6)``.
    metric : str, default "Collaboration_hours"
        Exact column name in the DataFrame. For a localised export, supply
        the local column name. Choosing a different activity metric can
        change which weeks are flagged.

    Returns
    -------
    str, pandas.DataFrame, or matplotlib.figure.Figure
        A diagnostic string, a filtered dataset, or a line chart
        depending on *return_type*.

    Examples
    --------
    Return a text summary of detected holiday weeks:

    >>> import vivainsights as vi
    >>> pq_data = vi.load_pq_data()
    >>> vi.identify_holidayweeks(pq_data, sd=0.75, return_type="text")

    Detect holiday weeks using meeting hours:

    >>> vi.identify_holidayweeks(pq_data, metric="Meeting_hours")

    Return a line chart highlighting holiday weeks:

    >>> vi.identify_holidayweeks(pq_data, sd=0.75, return_type="plot")

    Return a cleaned dataset with holiday weeks removed:

    >>> vi.identify_holidayweeks(pq_data, sd=0.75, return_type="cleaned_data")

    Return the dataset with holiday weeks labelled:

    >>> vi.identify_holidayweeks(pq_data, sd=0.75, return_type="labelled_data")
    """

    for column in ("MetricDate", metric):
        if column not in data.columns:
            raise ValueError(f"The required variable {column} is not present in the dataframe.")
    try:
        data["MetricDate"] = pd.to_datetime(data["MetricDate"])
    except (ValueError, TypeError) as exc:
        raise ValueError("`MetricDate` must contain valid dates in YYYY-MM-DD format.") from exc

    observed = data["MetricDate"].notna() & data[metric].notna()
    activity = data.loc[observed, metric]
    if not pd.api.types.is_numeric_dtype(activity):
        if not all(isinstance(value, (Real, Decimal)) for value in activity):
            raise ValueError(f"The metric column {metric} is not numeric.")
        activity = activity.astype(object).astype(float)

    weekly = activity.groupby(data.loc[observed, "MetricDate"]).mean().dropna()
    if weekly.empty and return_type in ("text", "plot"):
        raise ValueError(f"No valid weekly observations for {metric}.")
    mean = weekly.mean()
    flagged = weekly[(weekly - mean) / weekly.std() < -sd]
    default_metric = metric == "Collaboration_hours"
    label = "collaboration hours" if default_metric else us_to_space(metric)

    if return_type == "text":
        displayed_mean = str(round(mean, 1))
        if default_metric:
            description = f"collaboration was {sd} standard deviations below the mean ({displayed_mean})"
        else:
            unit = "standard deviation" if sd == 1 else "standard deviations"
            description = f"the average for {label} was more than {sd} {unit} below the mean ({displayed_mean})"
        if flagged.empty:
            return f"There are no weeks where {description}."
        dates = ", ".join(flagged.index.strftime("`%m/%d/%Y`"))
        return f"The weeks where {description} are: {dates}"

    holidayweek = data["MetricDate"].isin(flagged.index)
    if return_type in ["labelled_data", "dirty_data", "data_dirty"]:
        return data.assign(holidayweek=holidayweek)

    if return_type in ["cleaned_data", "data_cleaned"]:
        if flagged.empty:
            detail = "" if default_metric else f" for {label}"
            print(f"No holiday weeks were removed. Standard deviation threshold{detail} was {sd}.")
        else:
            dates = ", ".join(flagged.index.strftime("%Y-%m-%d"))
            print(f"The weeks {dates} have been flagged as holiday weeks and removed from the data.")
            print(f"This is based on a standard deviation of {sd} below the mean {label}.")
        return data[~holidayweek]

    if return_type == "holidayweeks_data":
        return data[holidayweek]

    if return_type == "plot":
        fig, ax = plt.subplots(figsize=figsize if figsize else (8, 6))
        values = weekly.round(0) if default_metric else weekly
        ax.plot(weekly.index, values, color="#1d627e", linewidth=3)
        ax.scatter(flagged.index, values.loc[flagged.index], color="#fe7f4f",
                   marker="o", s=150, zorder=3)
        subtitle = f"Average {label} where markers indicate holiday weeks"
        caption = "Data from week of {} to week of {}".format(
            weekly.index.min().strftime("%b %d, '%y"), weekly.index.max().strftime("%b %d, '%y")
        )
        ax.set_xlabel("Date", fontsize=12, fontweight="bold")
        ax.set_ylabel("Collaboration Hours" if default_metric else label, fontsize=12, fontweight="bold")
        if values.min() >= 0:
            ax.set_ylim(0, None)
        ax.text(0, 1.10, "Holiday Weeks", transform=ax.transAxes, fontsize=16, fontweight="bold")
        ax.text(0, 1.05, subtitle, transform=ax.transAxes, fontsize=12)
        ax.text(0, -0.25, caption, transform=ax.transAxes, fontsize=12)
        ax.set_xticks(weekly.index)
        ax.set_xticklabels(weekly.index.strftime("%b %d, '%y"), rotation=45, ha="right")
        ax.grid(False)
        fig.subplots_adjust(bottom=0.25, top=0.85)
        return fig

    raise ValueError("Invalid `return_type`. Choose 'text', 'labelled_data', 'cleaned_data', "
                     "'holidayweeks_data', or 'plot'.")
