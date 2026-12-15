import unittest
from math import exp, sqrt

import pandas as pd

import vivainsights as vi


class TestGlintSentiment(unittest.TestCase):
    def setUp(self):
        weeks = pd.date_range("2026-01-12", periods=12, freq="7D")
        self.usage = pd.DataFrame(
            [(p, week, 20 if p >= 6 else 0) for p in range(12) for week in weeks],
            columns=["PersonId", "MetricDate", "Actions"],
        )
        self.usage["Other Copilot actions"] = 100
        self.survey = pd.DataFrame({
            "PersonId": range(12), "Glint_Item": "Trust",
            "Score": [5, 5, 5, 5, 1, 3, 5, 5, 1, 1, 1, 3],
        })

    def analyse(self, **kwargs):
        return vi.copilot_usage_glint_sentiment(
            self.usage, self.survey, "2026-04-08", "Actions", **kwargs
        ).set_index("Segment")

    def test_direction_interval_and_neutral_mean(self):
        result = self.analyse()
        power = result.loc["Power User"]
        self.assertEqual(power.n, 6)
        self.assertEqual(power.NonNeutralN, 5)
        self.assertAlmostEqual(power.MeanScore, 250 / 6)
        self.assertAlmostEqual(power.OddsRatio, 1 / 6)
        margin = 1.96 * sqrt(1/2 + 1/3 + 1/4 + 1)
        self.assertAlmostEqual(power.Lower95, exp(-margin) / 6)
        self.assertAlmostEqual(power.Upper95, exp(margin) / 6)
        self.assertEqual(self.analyse(reference="Power User").loc["Non-user", "OddsRatio"], 6)

    def test_one_segment_per_person_and_calendar_window(self):
        self.usage.loc[self.usage.PersonId >= 6, "Actions"] = ([1, 1] + [0]*10) * 6
        self.usage = pd.concat([self.usage, pd.DataFrame({
            "PersonId": [6, 6], "MetricDate": pd.to_datetime(["2026-01-05", "2026-04-06"]),
            "Actions": [500, 500],
        })], ignore_index=True)
        self.assertEqual(self.analyse().n.to_dict(), {"Low User": 6, "Non-user": 6})

    def test_incomplete_histories_are_excluded(self):
        self.usage = self.usage.drop(index=0)
        self.usage.loc[72, "Actions"] = float("nan")
        with self.assertWarnsRegex(UserWarning, "complete"):
            self.assertEqual(self.analyse().n.to_dict(), {"Non-user": 5, "Power User": 5})

    def test_item_specific_suppression(self):
        other = self.survey.assign(Glint_Item="Work")
        other.loc[0, "Score"] = 3
        self.survey = pd.concat([self.survey, other], ignore_index=True)
        result = self.analyse()
        work = result[result.Glint_Item == "Work"]
        self.assertTrue(pd.isna(work.loc["Non-user", "NonNeutralN"]))
        self.assertTrue(work.OddsRatio.isna().all())
        self.assertEqual(result.OddsRatio.count(), 1)
        self.assertTrue(self.analyse(min_group_size=7).empty)
        self.assertTrue(self.analyse(min_group_size=6).NonNeutralN.isna().all())

    def test_custom_scale_and_zero_cells(self):
        self.survey["Score"] = [6]*6 + [2]*6
        result = self.analyse(item_options=7, favourable_min=6, unfavourable_max=2)
        self.assertAlmostEqual(result.loc["Power User", "OddsRatio"], (0.5 / 6.5)**2)
        self.assertAlmostEqual(result.loc["Power User", "MeanScore"], 100 / 6)

    def test_missing_reference_and_missing_scores(self):
        self.survey.loc[:1, "Score"] = float("nan")
        result = self.analyse()
        self.assertEqual(list(result.index), ["Power User"])
        self.assertTrue(result.OddsRatio.isna().all())

    def test_invalid_inputs(self):
        for options in ({"min_group_size": 4}, {"reference": "Largest"}, {"favourable_min": 2}):
            with self.assertRaises(ValueError):
                self.analyse(**options)
        for frame in (self.usage, self.survey):
            frame.loc[len(frame)] = frame.iloc[0]
            with self.assertRaisesRegex(ValueError, "one .* row"):
                self.analyse()
            frame.drop(index=len(frame)-1, inplace=True)
        self.survey.loc[0, "Score"] = 6
        with self.assertRaisesRegex(ValueError, "Score"):
            self.analyse()
