import unittest
from decimal import Decimal
from fractions import Fraction
from unittest.mock import patch
import pandas as pd
import matplotlib.pyplot as plt
import vivainsights as vi
import warnings

class TestIdentifyHolidayweeks(unittest.TestCase):
    def setUp(self):
        # set up pq_data
        self.pq_data = vi.load_pq_data()

    def test_localised_metric_without_collaboration_hours(self):
        metric = "Heures de réunion"
        data = pd.DataFrame({
            "MetricDate": pd.date_range("2026-01-04", periods=4, freq="W").repeat(2),
            metric: [10, 10, 0, 1, 10, 10, 10, 10],
        })
        flagged = vi.identify_holidayweeks(data, metric=metric, return_type="labelled_data")
        self.assertEqual(flagged.index[flagged.holidayweek].tolist(), [2, 3])
        summary = vi.identify_holidayweeks(data, metric=metric)
        self.assertIn(metric, summary)
        self.assertIn("01/11/2026", summary)
        with patch("builtins.print") as output:
            cleaned = vi.identify_holidayweeks(data, metric=metric, return_type="cleaned_data")
        self.assertIn(metric, str(output.call_args))
        pd.testing.assert_frame_equal(cleaned, data.drop([2, 3]))

        fig = vi.identify_holidayweeks(data, metric=metric, return_type="plot")
        self.addCleanup(plt.close, fig)
        ax = fig.axes[0]
        self.assertEqual(ax.get_ylabel(), metric)
        self.assertIn(metric, ax.texts[1].get_text())
        self.assertEqual(list(ax.lines[0].get_ydata()), [10, 0.5, 10, 10])

    def test_explicit_metric_overrides_default(self):
        data = pd.DataFrame({
            "MetricDate": pd.date_range("2026-01-04", periods=4, freq="W"),
            "Collaboration_hours": [0, 10, 10, 10],
            "Meeting_hours": [10, 0, 10, 10],
        })
        default = vi.identify_holidayweeks(data, 1, "holidayweeks_data", None)
        alternative = vi.identify_holidayweeks(data, metric="Meeting_hours",
                                                return_type="holidayweeks_data")
        self.assertEqual(default.index.tolist(), [0])
        self.assertEqual(alternative.index.tolist(), [1])

    def test_object_backed_collaboration_hours(self):
        for numeric in (Decimal, Fraction):
            with self.subTest(numeric=numeric):
                data = pd.DataFrame({
                    "MetricDate": pd.date_range("2026-01-04", periods=4, freq="W"),
                    "Collaboration_hours": [numeric(n) for n in (10, 0, 10, 10)],
                })
                result = vi.identify_holidayweeks(data, return_type="holidayweeks_data")
                pd.testing.assert_frame_equal(result, data.iloc[[1]])

    def test_missing_dates_excluded_before_metric_validation(self):
        data = pd.DataFrame({
            "MetricDate": list(pd.date_range("2026-01-04", periods=4, freq="W")) + [pd.NaT],
            "Collaboration_hours": [10, 0.5, 10, 10, "-"],
        })
        result = vi.identify_holidayweeks(data, return_type="holidayweeks_data")
        self.assertEqual(result.index.tolist(), [1])

    def test_float32_summary_precision(self):
        for dtype in ("float32", "Float32"):
            with self.subTest(dtype=dtype):
                data = pd.DataFrame({
                    "MetricDate": pd.date_range("2026-01-04", periods=4, freq="W"),
                    "Collaboration_hours": pd.Series([10, 0.5, 10, 10], dtype=dtype),
                })
                self.assertIn("mean (7.6)", vi.identify_holidayweeks(data))

    def test_no_weekly_observations(self):
        for dtype in ("float64", "Float64", "datetime64[ns]"):
            with self.subTest(dtype=dtype):
                data = pd.DataFrame({
                    "MetricDate": ["2026-01-04"],
                    "Meeting_hours": pd.Series([None], dtype=dtype),
                })
                with self.assertRaisesRegex(ValueError, "No valid weekly observations for Meeting_hours"):
                    vi.identify_holidayweeks(data, metric="Meeting_hours")

    def test_invalid_metric(self):
        with self.assertRaisesRegex(ValueError, "Missing_metric"):
            vi.identify_holidayweeks(self.pq_data, metric="Missing_metric")
        with self.assertRaisesRegex(ValueError, "PersonId is not numeric"):
            vi.identify_holidayweeks(self.pq_data, metric="PersonId")
        
    def test_return_type_text(self):
        with warnings.catch_warnings(record=True) as w:
            result = vi.identify_holidayweeks(data = self.pq_data, return_type="text")
            
            # Check if the result is a string
            self.assertIsInstance(result, str)        
        
            # Check if any warnings were generated
            self.assertLess(len(w), 1)
        
    def test_return_type_holidayweeks_data(self):
        result = vi.identify_holidayweeks(data=self.pq_data, return_type="holidayweeks_data")
        
        # Check if the result is a Pandas DataFrame
        self.assertIsInstance(result, pd.DataFrame)
        
    def test_return_type_data_cleaned(self):
        result = vi.identify_holidayweeks(data=self.pq_data, return_type="data_cleaned")
        
        # Check if the result is a Pandas DataFrame
        self.assertIsInstance(result, pd.DataFrame)
        
    def test_return_type_data_dirty(self):
        result = vi.identify_holidayweeks(data=self.pq_data, return_type="data_dirty")
        
        # Check if the result is a Pandas DataFrame
        self.assertIsInstance(result, pd.DataFrame)
        
    def test_return_type_plot(self):
        result = vi.identify_holidayweeks(data=self.pq_data, return_type="plot")
        
        # Check if the result is a Matplotlib plot
        self.assertIsInstance(result, plt.Figure)
        
        # Close all matplotlib windows
        plt.close('all')        
            
            