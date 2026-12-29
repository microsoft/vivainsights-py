vivainsights.analyze_glint_odds
===============================

.. automodule:: vivainsights.analyze_glint_odds
   :members:

See the :doc:`worked example <../copilot_usage_glint_sentiment>` for
organisational comparisons and a separate Copilot segmentation workflow.

.. figure:: ../_static/glint-odds-example.png
   :alt: Adjusted engagement odds ratios for Habitual and Power Users relative to Non-users

   Synthetic example from the notebook. The proportional odds model adjusts
   for organisation. The bars show 95% confidence intervals.

Design background
-----------------

Ben Tankus's `original contribution <https://github.com/microsoft/vivainsights-py/pull/39/commits/4a8ceba45c31169f8d6793e561956dad303a8482>`_
connected weekly Copilot activity with Glint favourability in one CSV workflow.
It compared the highest and lowest observed odds for each item, so the groups
being compared could change from question to question.

The revised function takes a prepared survey table and a fixed reference
group. Analysts can compare existing groups directly or use
:func:`~vivainsights.identify_usage_segments.identify_usage_segments` to
classify weekly activity before joining it to the survey. This keeps eligibility,
timing and linkage decisions visible. Binary comparisons retain the original
focus on favourable versus unfavourable responses. The proportional odds
option uses the full ordered scale, including neutral responses.
