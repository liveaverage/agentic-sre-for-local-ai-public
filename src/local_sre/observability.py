"""Public evidence summaries. Never project raw tool payloads or model reasoning."""


def inspection_summary(snapshot):
    port = snapshot.get('proxy_upstream_port')
    host = snapshot.get('wiki_db_host')
    ready = snapshot.get('db_ready')
    return [
        {'tier': 'proxy', 'name': 'NGINX',
         'state': 'fault' if port not in [None, 3000] else 'ok' if port == 3000 else 'unknown',
         'finding': 'The proxy points at the wrong application port.' if port not in [None, 3000]
                    else 'The proxy targets the expected application port.' if port == 3000
                    else 'Proxy configuration has not been confirmed.'},
        {'tier': 'wiki', 'name': 'Wiki.js',
         'state': 'ok' if host == 'db' else 'fault' if host else 'unknown',
         'finding': 'The application uses the expected database address.' if host == 'db'
                    else 'The application points at a different database address.' if host
                    else 'Application configuration has not been confirmed.'},
        {'tier': 'database', 'name': 'PostgreSQL',
         'state': 'ok' if ready is True else 'fault' if ready is False else 'unknown',
         'finding': 'The database is available.' if ready is True else 'The database is not ready.'
                    if ready is False else 'Database readiness has not been confirmed.'},
    ]


def explain_inspection(inspection):
    if not inspection:
        return 'The inspection has not returned yet. I will compare each tier with the local recovery runbook before proposing a change.'
    faults = [item['finding'] for item in inspection if item['state'] == 'fault']
    if faults:
        return ' '.join(faults) + ' This is evidence gathered so far. No repair is authorized. When the investigation finishes, a separate review card will let you approve a validated change.'
    return 'The checked configuration and database readiness match the expected topology. The original page and database record must still pass verification before recovery is claimed.'
