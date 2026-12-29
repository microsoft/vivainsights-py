import unittest

import numpy as np
import pandas as pd

import vivainsights as vi


class TestAnalyzeGlintOdds(unittest.TestCase):
    def setUp(self):
        counts = {
            "Reference": [12, 10, 8, 6, 4],
            "Treatment": [4, 6, 8, 10, 12],
        }
        records = []
        person_id = 0
        for group, score_counts in counts.items():
            for score, count in enumerate(score_counts, start=1):
                for _ in range(count):
                    records.append({
                        "PersonId": person_id,
                        "Organization": group,
                        "Glint_Item": "Trust",
                        "Score": score,
                        "Age": 25 + person_id % 20,
                        "Region": "East" if person_id % 2 else "West",
                    })
                    person_id += 1
        self.data = pd.DataFrame(records)

    def analyze(self, **kwargs):
        return vi.analyze_glint_odds(
            self.data, "Organization", reference="Reference", **kwargs
        )

    def test_auto_uses_proportional_odds_and_reports_descriptives(self):
        result = self.analyze()
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row.Method, "proportional_odds")
        self.assertEqual(row.Group, "Treatment")
        self.assertEqual(row.n, 40)
        self.assertEqual(row.ReferenceN, 40)
        self.assertTrue(row.Converged)
        self.assertGreater(row.OddsRatio, 1)
        self.assertLess(row.CILower, row.OddsRatio)
        self.assertGreater(row.CIUpper, row.OddsRatio)
        self.assertLessEqual(row.p, 1)
        self.assertGreater(row.MeanScore, row.ReferenceMeanScore)
        self.assertEqual(row.Adjustment, "None")

    def test_binary_auto_accepts_zero_one_and_one_two(self):
        frame = self.data.copy()
        frame["Score"] = (frame["Score"] >= 4).astype(int)
        result = vi.analyze_glint_odds(
            frame, "Organization", "Reference", item_options=2
        )
        self.assertEqual(result.iloc[0].Method, "binary")
        self.assertTrue(result.iloc[0].Converged)
        frame["Score"] += 1
        result = vi.analyze_glint_odds(
            frame, "Organization", "Reference", item_options=2
        )
        self.assertEqual(result.iloc[0].Method, "binary")
        # Both supported encodings retain the same direction and estimate.
        zero_one = frame.assign(Score=frame["Score"] - 1)
        baseline = vi.analyze_glint_odds(
            zero_one, "Organization", "Reference", item_options=2
        )
        self.assertAlmostEqual(result.iloc[0].OddsRatio, baseline.iloc[0].OddsRatio)

    def test_summary_includes_neutrals_and_suppresses_small_groups(self):
        self.data.loc[:3, "Organization"] = "Small"
        self.data["Organization"] = self.data.Organization.astype("category")
        options = dict(method="binary", favourable_min=4, unfavourable_max=2)
        summary = self.analyze(return_type="summary", **options).set_index("Group")
        self.assertNotIn("Small", summary.index)
        self.assertNotIn("Small", summary.index.categories)
        self.assertEqual(summary.loc["Treatment", "n"], 40)
        self.assertAlmostEqual(summary.loc["Treatment", "FavourablePct"], 55)
        self.assertAlmostEqual(summary.loc["Treatment", "MeanScore"], 62.5)
        model = self.analyze(**options)
        self.assertEqual(model.iloc[0].n, 32)
        self.assertAlmostEqual(model.iloc[0].OddsRatio, (22 / 10) / (10 / 18))

    def test_custom_groups_and_two_items_with_categorical_adjustment(self):
        data = self.data.rename(columns={"Glint_Item": "Question", "Score": "Rating"})
        data["Segment"] = np.arange(len(data)) % 3
        wave = pd.concat([data, data.assign(Question="Support")])
        table = vi.analyze_glint_odds(
            wave, "Segment", 0, item="Question", score="Rating", controls=["Region"]
        )
        self.assertEqual(len(table), 4)
        self.assertEqual(set(table.Group), {1, 2})
        self.assertTrue(table.Converged.all())

    def test_binary_cutoffs_exclude_neutral_scores_and_adjust_controls(self):
        result = self.analyze(
            method="binary",
            favourable_min=4,
            unfavourable_max=2,
            controls=["Age", "Region"],
        )
        self.assertEqual(result.iloc[0].Method, "binary")
        self.assertEqual(result.iloc[0].n, 32)
        self.assertEqual(result.iloc[0].ReferenceN, 32)
        self.assertEqual(result.iloc[0].Adjustment, "Age, Region")
        self.assertTrue(result.iloc[0].Converged)

    def test_suppresses_comparison_when_reference_drops_below_minimum(self):
        self.data.loc[
            (self.data.Organization == "Reference") & (self.data.PersonId > 3), "Age"
        ] = np.nan
        result = self.analyze(controls=["Age"])
        self.assertTrue(result.empty)

    def test_rejects_unstable_groups_duplicate_rows_and_invalid_scales(self):
        changed = self.data.copy()
        second_item = changed.iloc[[0]].copy()
        second_item["Glint_Item"] = "Psychological Safety"
        second_item["Organization"] = "Treatment"
        changed = pd.concat([changed, second_item], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "stable"):
            vi.analyze_glint_odds(changed, "Organization", "Reference")

        duplicate = pd.concat([self.data, self.data.iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "one response"):
            vi.analyze_glint_odds(duplicate, "Organization", "Reference")

        with self.assertRaisesRegex(ValueError, "favourable_min"):
            self.analyze(method="binary")
        with self.assertRaisesRegex(ValueError, "Score"):
            vi.analyze_glint_odds(
                self.data.assign(Score=6), "Organization", "Reference"
            )

    def test_perfect_separation_is_reported_without_model_fallback(self):
        frame = self.data.iloc[:10].copy()
        frame["Organization"] = ["Reference"] * 5 + ["Treatment"] * 5
        frame["Score"] = [0] * 5 + [1] * 5
        with self.assertRaisesRegex(RuntimeError, "Perfect separation"):
            vi.analyze_glint_odds(
                frame, "Organization", "Reference", item_options=2
            )

    def test_rejects_ambiguous_binary_summary(self):
        self.data["Score"] = 1
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.analyze(item_options=2, return_type="summary")

    def test_ordinal_separation_even_with_variation_in_both_groups(self):
        self.data["Score"] = [1, 2] * 20 + [4, 5] * 20
        with self.assertRaisesRegex(RuntimeError, "Ordinal separation"):
            self.analyze()

    def test_separation_from_controls_with_overlapping_group_ranges(self):
        self.data["Score"] = [1, 4, 2, 5] * 20
        with self.assertRaisesRegex(RuntimeError, "Separation in the adjusted"):
            self.analyze(controls=["Region"])

    def test_plot_is_a_log_scale_forest_plot(self):
        figure = self.analyze(return_type="plot")
        self.assertEqual(figure.axes[0].get_xscale(), "log")
        self.assertIn("Odds ratio", figure.axes[0].get_xlabel())
        import matplotlib.pyplot as plt
        plt.close(figure)


if __name__ == "__main__":
    unittest.main()
