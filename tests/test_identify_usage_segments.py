import unittest
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from vivainsights.identify_usage_segments import identify_usage_segments


class TestIdentifyUsageSegments(unittest.TestCase):
    
    def setUp(self):
        # Create sample test data
        np.random.seed(42)  # For reproducible tests
        self.test_data = pd.DataFrame({
            'PersonId': ['P1', 'P1', 'P1', 'P2', 'P2', 'P2'] * 10,
            'MetricDate': pd.date_range('2023-01-01', periods=60, freq='W'),
            'test_metric': np.random.randint(0, 20, 60)
        })
    
    def test_identify_usage_segments_12w_data(self):
        """Test 12w version returns data correctly."""
        result = identify_usage_segments(
            self.test_data, 
            metric='test_metric', 
            version='12w', 
            return_type='data'
        )
        
        # Check that result is a DataFrame
        self.assertIsInstance(result, pd.DataFrame)
        
        # Check that UsageSegments_12w column is present
        self.assertIn('UsageSegments_12w', result.columns)
        
        # Check that all expected segments are present
        expected_segments = ["Power User", "Habitual User", "Novice User", "Low User", "Non-user"]
        actual_segments = result['UsageSegments_12w'].dropna().unique()
        self.assertTrue(all(segment in expected_segments for segment in actual_segments))
    
    def test_identify_usage_segments_4w_data(self):
        """Test 4w version returns data correctly."""
        result = identify_usage_segments(
            self.test_data, 
            metric='test_metric', 
            version='4w', 
            return_type='data'
        )
        
        # Check that result is a DataFrame
        self.assertIsInstance(result, pd.DataFrame)
        
        # Check that UsageSegments_4w column is present
        self.assertIn('UsageSegments_4w', result.columns)
    
    def test_preset_power_thres_override(self):
        """Test that power_thres overrides the default for both presets."""
        data = pd.DataFrame({
            'PersonId': ['P1'] * 12,
            'MetricDate': pd.date_range('2023-01-01', periods=12, freq='W'),
            'test_metric': [14] * 12
        })
        for version in ('12w', '4w'):
            with self.subTest(version=version):
                default_result = identify_usage_segments(
                    data.copy(),
                    metric='test_metric',
                    version=version,
                    return_type='data'
                )
                override_result = identify_usage_segments(
                    data.copy(),
                    metric='test_metric',
                    version=version,
                    return_type='data',
                    power_thres=14
                )

                for segment in ('UsageSegments_12w', 'UsageSegments_4w'):
                    self.assertEqual(default_result.iloc[-1][segment], 'Habitual User')
                    self.assertEqual(override_result.iloc[-1][segment], 'Power User')

    def test_missing_single_and_multiple_metrics(self):
        data = pd.DataFrame({
            'PersonId': ['P1'],
            'MetricDate': pd.to_datetime(['2023-01-01']),
            'metric_a': [np.nan],
            'metric_b': [np.nan]
        })

        single = identify_usage_segments(data.copy(), metric='metric_a', version='4w')
        multiple = identify_usage_segments(
            data.copy(), metric_str=['metric_a', 'metric_b'], version='4w'
        )
        table = identify_usage_segments(
            data.copy(), metric='metric_a', version='4w', return_type='table'
        )

        self.assertIsNone(single.iloc[0]['UsageSegments_4w'])
        self.assertEqual(multiple.iloc[0]['UsageSegments_4w'], 'Non-user')
        self.assertTrue(table.empty)

    def test_identify_usage_segments_custom_data(self):
        """Test custom parameters version returns data correctly."""
        result = identify_usage_segments(
            self.test_data, 
            metric='test_metric', 
            version=None,
            threshold=2,
            width=3,
            max_window=8,
            power_thres=10,
            return_type='data'
        )
        
        # Check that result is a DataFrame
        self.assertIsInstance(result, pd.DataFrame)
        
        # Check that UsageSegments column is present (not versioned)
        self.assertIn('UsageSegments', result.columns)
        
        # Check that custom rolling average column is present
        self.assertIn('target_metric_l8w', result.columns)
    
    def test_identify_usage_segments_table_12w(self):
        """Test table return type for 12w version."""
        result = identify_usage_segments(
            self.test_data, 
            metric='test_metric', 
            version='12w', 
            return_type='table'
        )
        
        # Check that result is a DataFrame
        self.assertIsInstance(result, pd.DataFrame)
        
        # Check that columns are the expected usage segments
        expected_columns = ["Non-user", "Low User", "Novice User", "Habitual User", "Power User"]
        self.assertListEqual(list(result.columns), expected_columns)
        
        # Check that index is MetricDate
        self.assertTrue(all(isinstance(idx, pd.Timestamp) for idx in result.index))

    def test_table_counts_distinct_people(self):
        duplicate_data = pd.concat(
            [self.test_data, self.test_data.iloc[[0]]],
            ignore_index=True
        )

        result = identify_usage_segments(
            duplicate_data,
            metric='test_metric',
            version='12w',
            return_type='table'
        )

        first_date = self.test_data.iloc[0]['MetricDate']
        expected_people = duplicate_data.loc[
            duplicate_data['MetricDate'] == first_date, 'PersonId'
        ].nunique()
        self.assertEqual(result.loc[first_date].sum(), expected_people)
    
    def test_identify_usage_segments_table_custom(self):
        """Test table return type for custom parameters."""
        result = identify_usage_segments(
            self.test_data, 
            metric='test_metric', 
            version=None,
            threshold=2,
            width=3,
            max_window=8,
            power_thres=10,
            return_type='table'
        )
        
        # Check that result is a DataFrame
        self.assertIsInstance(result, pd.DataFrame)
        
        # Check that columns are the expected usage segments
        expected_columns = ["Non-user", "Low User", "Novice User", "Habitual User", "Power User"]
        self.assertListEqual(list(result.columns), expected_columns)
    
    def test_identify_usage_segments_plot_12w(self):
        """Test plot return type for 12w version."""
        result = identify_usage_segments(
            self.test_data, 
            metric='test_metric', 
            version='12w', 
            return_type='plot'
        )
        
        # Check that result is a matplotlib Figure
        self.assertIsInstance(result, plt.Figure)
    
    def test_identify_usage_segments_plot_custom(self):
        """Test plot return type for custom parameters."""
        result = identify_usage_segments(
            self.test_data, 
            metric='test_metric', 
            version=None,
            threshold=2,
            width=3,
            max_window=8,
            power_thres=10,
            return_type='plot'
        )
        
        # Check that result is a matplotlib Figure
        self.assertIsInstance(result, plt.Figure)
    
    def test_validation_missing_custom_params(self):
        """Test that validation catches missing custom parameters."""
        with self.assertRaises(ValueError) as context:
            identify_usage_segments(
                self.test_data, 
                metric='test_metric', 
                version=None,
                threshold=2  # Missing other parameters
            )
        
        self.assertIn("threshold, width, max_window, and power_thres must be provided", str(context.exception))
    
    def test_validation_invalid_version(self):
        """Test that validation catches invalid version."""
        with self.assertRaises(ValueError) as context:
            identify_usage_segments(
                self.test_data, 
                metric='test_metric', 
                version='invalid'
            )
        
        self.assertIn("version must be '12w', '4w', or None", str(context.exception))
    
    def test_validation_invalid_return_type(self):
        """Test that validation catches invalid return_type."""
        with self.assertRaises(ValueError) as context:
            identify_usage_segments(
                self.test_data, 
                metric='test_metric', 
                return_type='invalid'
            )
        
        self.assertIn("return_type must be 'data', 'plot', or 'table'", str(context.exception))
    
    def test_validation_no_metric(self):
        """Test that validation catches missing metric parameters."""
        with self.assertRaises(ValueError) as context:
            identify_usage_segments(self.test_data)
        
        self.assertIn("Please provide either a metric or a metric_str", str(context.exception))


if __name__ == '__main__':
    unittest.main()