---
layout: page
title: status
permalink: /status/
description: Build health for this site, collected daily from GitHub Actions.
nav: true
nav_order: 7
chart:
  chartjs: true
---

{% assign s = site.data.ci_stats %}
{% if s == nil or s.total_runs == 0 %}

No CI data yet. The **CI stats** workflow fills this page once GitHub Actions has run history.

{% else %}

_Last {{ s.window_days }} days · {{ s.total_runs }} completed workflow runs · updated {{ s.generated_at }}_

| Metric                          | Value                                                    | Target                         |
| :------------------------------ | :------------------------------------------------------- | :----------------------------- |
| Build success rate              | **{{ s.success_rate }}%**                                | above {{ s.targets.success_rate }}% {% if s.success_rate >= s.targets.success_rate %}✅{% else %}⚠️{% endif %} |
| Average build time              | {{ s.avg_build_minutes }} min                            | trend                          |
| Average queue wait              | {{ s.avg_queue_minutes }} min                            | under {{ s.targets.queue_minutes }} min {% if s.avg_queue_minutes < s.targets.queue_minutes %}✅{% else %}⚠️{% endif %} |
| Deployment frequency            | {{ s.dora.deploys_per_week }} per week                   | DORA                           |
| Change failure rate             | {% if s.dora.change_failure_rate %}{{ s.dora.change_failure_rate }}%{% else %}0%{% endif %} | DORA |
| Mean time to recovery (MTTR)    | {% if s.dora.mttr_hours %}{{ s.dora.mttr_hours }} hours{% else %}no failures to recover from{% endif %} | DORA |

### Daily success rate

```chartjs
{
  "type": "line",
  "data": {
    "labels": {{ s.daily.dates | jsonify }},
    "datasets": [
      { "label": "Success rate (%)", "data": {{ s.daily.success_rate | jsonify }}, "borderColor": "#2563eb", "backgroundColor": "#2563eb", "spanGaps": true, "tension": 0.2 },
      { "label": "Target ({{ s.targets.success_rate }}%)", "data": [{% for d in s.daily.dates %}{{ s.targets.success_rate }}{% unless forloop.last %},{% endunless %}{% endfor %}], "borderColor": "#16a34a", "borderDash": [6, 4], "pointRadius": 0, "fill": false }
    ]
  },
  "options": { "scales": { "y": { "min": 0, "max": 100 } } }
}
```

### Build time and queue wait (minutes)

```chartjs
{
  "type": "line",
  "data": {
    "labels": {{ s.daily.dates | jsonify }},
    "datasets": [
      { "label": "Avg build time", "data": {{ s.daily.build_minutes | jsonify }}, "borderColor": "#9333ea", "backgroundColor": "#9333ea", "spanGaps": true, "tension": 0.2 },
      { "label": "Avg queue wait", "data": {{ s.daily.queue_minutes | jsonify }}, "borderColor": "#ea580c", "backgroundColor": "#ea580c", "spanGaps": true, "tension": 0.2 },
      { "label": "Queue target ({{ s.targets.queue_minutes }} min)", "data": [{% for d in s.daily.dates %}{{ s.targets.queue_minutes }}{% unless forloop.last %},{% endunless %}{% endfor %}], "borderColor": "#16a34a", "borderDash": [6, 4], "pointRadius": 0, "fill": false }
    ]
  },
  "options": { "scales": { "y": { "min": 0 } } }
}
```

### Failures by category

```chartjs
{
  "type": "bar",
  "data": {
    "labels": ["Build", "Test", "Infrastructure", "Deployment"],
    "datasets": [
      {
        "label": "Failed runs",
        "data": [{{ s.failures_by_category.build }}, {{ s.failures_by_category.test }}, {{ s.failures_by_category.infrastructure }}, {{ s.failures_by_category.deployment }}],
        "backgroundColor": ["#64748b", "#eab308", "#0ea5e9", "#dc2626"]
      }
    ]
  },
  "options": { "plugins": { "legend": { "display": false } }, "scales": { "y": { "beginAtZero": true, "ticks": { "precision": 0 } } } }
}
```

{% endif %}
