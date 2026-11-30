# Visual tour

[Back to the README](../README.md)

These are interface previews captured with disposable test fixtures and fictional operations content.
Model identity and accelerator readings are sample values, not measurements. Generic compute labels
keep the visuals independent of a particular hardware vendor. The production server has no simulated
agent mode: a real deployment requires its local model, agent runtime and application stack.

## The shared display

![Incident dashboard with the service path, local agent, tool broker, approval boundary and sample metrics](images/dashboard.png)

The service path shows the portal, proxy, wiki and database. The lower path shows the agent, runtime
policy, inference service, tool broker and human approval. The display summarizes application events
and tool outcomes. It does not expose hidden model reasoning, raw operational logs or a packet trace.
Sample values appear in this documentation capture. A deployed monitor uses its actual model and
accelerator counters and marks unavailable values accordingly.

## The authority stays outside the model

```mermaid
flowchart TB
    subgraph private[Private local services]
        app[Application controller] -->|Request investigation| agent[Hermes agent in OpenShell]
        agent -->|Inference| model[Local model endpoint]
        agent -->|Inspect, read runbook, propose| broker[Scoped MCP tool broker]
        broker -->|Validated proposal| app
        app -->|Approved fixed operation| adapter[Trusted repair adapter]
        adapter --> stack[NGINX / Wiki.js / PostgreSQL]
        stack -->|Original page and database verification| app
    end
    phone[Participant phone] -->|Guided investigation| app
    phone -->|Exact proposal approval| app
    app -.->|Sanitized activity| monitor[Shared display]
```

The diagram summarizes responsibilities. OpenShell constrains the agent's runtime environment and
destinations. The private broker validates the allowed tools and current incident. The application
binds an immutable proposal to the current participant and scenario generation. The trusted adapter
uses application-control credentials to execute only the approved operation. Those credentials stay
outside the agent sandbox. See the [runtime design](runtime-architecture.md) and
[security boundaries](security-design.md) for the implementation details.

## The phone is the control surface

| Investigate | Approve | Verify |
| --- | --- | --- |
| ![Guided investigation controls](images/phone-investigate.png) | ![Approval for one exact operation](images/phone-approve.png) | ![Recovered procedure and ended control session](images/phone-recovered.png) |

One-use invitations admit participants to the queue. A session owns an isolated incident, while the
default local inference slot handles one investigation at a time. Other attendees can follow the
shared display. A proposal cannot authorize its own execution: the participant must explicitly approve.
Completion and reset revoke the turn's repair authority.

## An explanation after the repair

The optional **Explain this recovery** view connects the inspection, runbook lookup, proposal,
approval, fixed repair and verification. It uses recorded evidence and tool outcomes. It does not
publish the model's private chain of thought or turn an earlier approval into permission for another repair.

<details>
<summary>View the example recovery explanation</summary>

<img src="images/recovery-explanation.png" width="390" alt="Expanded recovery explanation describing the inspection, runbook, scoped proposal, human approval, fixed repair and final verification">

</details>

## Reusing the visuals

The captures show the public interface with a neutral project mark, system fonts and generic compute
labels. They contain no corporate account, production log, private deployment address or live invitation.
The pictured invitation points to a stopped loopback-only preview. Keep the sample-data disclosure if
you reuse these images in a walkthrough. They are illustrations of the user experience, not evidence
that a particular machine or model passed qualification.
