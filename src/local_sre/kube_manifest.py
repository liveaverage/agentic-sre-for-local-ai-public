"""Trusted provisioning manifests. Nothing in this module accepts attendee or model input."""

from .settings import ROOT


def lane_objects(runtime, lane):
    folder, _ = runtime.paths(lane)
    namespace = "sre-" + lane
    images = dict(line.split("=", 1) for line in (ROOT / "deploy/images.lock.env").read_text().splitlines())
    objects = [
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": namespace,
                "labels": {
                    "sre-demo": "scenario",
                    "pod-security.kubernetes.io/enforce": "restricted",
                    "pod-security.kubernetes.io/enforce-version": "v1.36",
                },
            },
        }
    ]

    def resource(kind, name, spec=None, **extra):
        obj = {"apiVersion": "v1", "kind": kind, "metadata": {"name": name, "namespace": namespace}, **extra}
        if spec is not None:
            obj["spec"] = spec
        objects.append(obj)
        return obj

    resource(
        "Secret",
        "database",
        type="Opaque",
        stringData={"database_password": (folder / "database-password").read_text().strip()},
    )
    resource("ConfigMap", "wiki-config", data={"config.yml": (folder / "wiki-config.yml").read_text()})
    resource("ConfigMap", "proxy-config", data={"default.conf": (folder / "nginx.conf").read_text()})
    for name in ["database", "wiki-data"]:
        resource(
            "PersistentVolumeClaim",
            name,
            {
                "accessModes": ["ReadWriteOnce"],
                "storageClassName": "microk8s-hostpath",
                "resources": {"requests": {"storage": "1Gi"}},
            },
        )

    def deployment(name, image, uid, port, env, volumes, mounts, memory):
        container = {
            "name": name,
            "image": image,
            "imagePullPolicy": "Never",
            "env": [{"name": k, "value": str(v)} for k, v in env.items()],
            "ports": [{"containerPort": port}],
            "volumeMounts": mounts,
            "securityContext": {
                "allowPrivilegeEscalation": False,
                "readOnlyRootFilesystem": True,
                "capabilities": {"drop": ["ALL"]},
            },
            "resources": {
                "requests": {"cpu": "100m", "memory": "64Mi"},
                "limits": {"cpu": "2", "memory": memory},
            },
            "readinessProbe": {"tcpSocket": {"port": port}, "periodSeconds": 2, "timeoutSeconds": 1},
        }
        pod = {
            "automountServiceAccountToken": False,
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": uid,
                "runAsGroup": uid,
                "fsGroup": uid,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [container],
            "volumes": volumes,
            "terminationGracePeriodSeconds": 5,
        }
        obj = resource(
            "Deployment",
            name,
            {
                "replicas": 1,
                "strategy": {"type": "Recreate"},
                "selector": {"matchLabels": {"app": name}},
                "template": {"metadata": {"labels": {"app": name}}, "spec": pod},
            },
        )
        obj["apiVersion"] = "apps/v1"
        resource("Service", name, {"selector": {"app": name}, "ports": [{"port": port, "targetPort": port}]})

    secret = {"name": "password", "secret": {"secretName": "database", "defaultMode": 0o440}}
    secret_mount = {"name": "password", "mountPath": "/run/secrets", "readOnly": True}
    deployment(
        "db",
        images["POSTGRES_IMAGE"],
        70,
        5432,
        {
            "POSTGRES_DB": "wiki",
            "POSTGRES_USER": "wiki",
            "POSTGRES_PASSWORD_FILE": "/run/secrets/database_password",
            "PGDATA": "/var/lib/postgresql/data/pgdata",
        },
        [
            secret,
            {"name": "data", "persistentVolumeClaim": {"claimName": "database"}},
            {"name": "run", "emptyDir": {}},
            {"name": "tmp", "emptyDir": {}},
        ],
        [
            secret_mount,
            {"name": "data", "mountPath": "/var/lib/postgresql/data"},
            {"name": "run", "mountPath": "/var/run/postgresql"},
            {"name": "tmp", "mountPath": "/tmp"},
        ],
        "512Mi",
    )
    deployment(
        "wiki",
        images["WIKI_IMAGE"],
        1000,
        3000,
        {
            "DB_TYPE": "postgres",
            "DB_HOST": "db",
            "DB_PORT": "5432",
            "DB_USER": "wiki",
            "DB_NAME": "wiki",
            "DB_PASS_FILE": "/run/secrets/database_password",
        },
        [
            secret,
            {"name": "config", "configMap": {"name": "wiki-config"}},
            {"name": "data", "persistentVolumeClaim": {"claimName": "wiki-data"}},
            {"name": "tmp", "emptyDir": {}},
        ],
        [
            secret_mount,
            {"name": "config", "mountPath": "/wiki/config.yml", "subPath": "config.yml", "readOnly": True},
            {"name": "data", "mountPath": "/wiki/data"},
            {"name": "tmp", "mountPath": "/tmp"},
        ],
        "1Gi",
    )
    deployment(
        "proxy",
        images["NGINX_IMAGE"],
        101,
        8080,
        {},
        [
            {"name": "config", "configMap": {"name": "proxy-config"}},
            {"name": "cache", "emptyDir": {}},
            {"name": "run", "emptyDir": {}},
            {"name": "tmp", "emptyDir": {}},
        ],
        [
            {"name": "config", "mountPath": "/etc/nginx/conf.d", "readOnly": True},
            {"name": "cache", "mountPath": "/var/cache/nginx"},
            {"name": "run", "mountPath": "/var/run"},
            {"name": "tmp", "mountPath": "/tmp"},
        ],
        "128Mi",
    )
    # Default deny all cross-namespace and external traffic. Only the local dependency chain and DNS work.
    resource("NetworkPolicy", "isolation", {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]})[
        "apiVersion"
    ] = "networking.k8s.io/v1"

    def policy(name, app, ingress, egress):
        resource(
            "NetworkPolicy",
            name,
            {
                "podSelector": {"matchLabels": {"app": app}},
                "policyTypes": ["Ingress", "Egress"],
                "ingress": ingress,
                "egress": egress,
            },
        )["apiVersion"] = "networking.k8s.io/v1"

    def peer(app):
        return {"podSelector": {"matchLabels": {"app": app}}}

    dns = {
        "to": [
            {
                "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
                "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
            }
        ],
        "ports": [{"protocol": p, "port": 53} for p in ["UDP", "TCP"]],
    }
    policy("proxy-chain", "proxy", [], [{"to": [peer("wiki")], "ports": [{"port": 3000}]}, dns])
    policy(
        "wiki-chain",
        "wiki",
        [{"from": [peer("proxy")], "ports": [{"port": 3000}]}],
        [{"to": [peer("db")], "ports": [{"port": 5432}]}, dns],
    )
    policy("database-chain", "db", [{"from": [peer("wiki")], "ports": [{"port": 5432}]}], [])
    role = resource(
        "Role",
        "sre-controller",
        rules=[
            {"apiGroups": [""], "resources": ["pods", "services"], "verbs": ["get", "list", "watch"]},
            {"apiGroups": [""], "resources": ["pods/log"], "verbs": ["get"]},
            {"apiGroups": [""], "resources": ["pods/exec", "pods/portforward"], "verbs": ["create", "get"]},
            {
                "apiGroups": [""],
                "resources": ["configmaps"],
                "resourceNames": ["wiki-config", "proxy-config"],
                "verbs": ["get", "patch", "update"],
            },
            {
                "apiGroups": ["apps"],
                "resources": ["deployments"],
                "resourceNames": ["db", "wiki", "proxy"],
                "verbs": ["get", "patch", "watch"],
            },
            {
                "apiGroups": ["apps"],
                "resources": ["deployments/scale"],
                "resourceNames": ["db"],
                "verbs": ["get", "patch", "update"],
            },
            {"apiGroups": ["apps"], "resources": ["replicasets"], "verbs": ["get", "list"]},
        ],
    )
    role["apiVersion"] = "rbac.authorization.k8s.io/v1"
    binding = resource(
        "RoleBinding",
        "sre-controller",
        subjects=[{"kind": "ServiceAccount", "name": "sre-controller", "namespace": "sre-control"}],
        roleRef={"kind": "Role", "name": "sre-controller", "apiGroup": "rbac.authorization.k8s.io"},
    )
    binding["apiVersion"] = "rbac.authorization.k8s.io/v1"
    return objects
