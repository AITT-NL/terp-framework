{% for category, kind in definitions.items() if category in sections[""] %}

### {{ kind["name"] }}
{% for note in sections[""][category] %}

- {{ note }}
{% endfor %}
{% endfor %}
{{ "\n" }}
