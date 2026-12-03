# Component diagram

What `whale-auth-tools` consists of and how it fits into the OpenLLM
deployment. Open WebUI is deployed by
[openllm-charts](https://github.com/ScilifelabDataCentre/openllm-charts); its
Event Functions live in `openllm-setup/openwebui-functionality`.

```mermaid
flowchart LR
    users["Users<br/>(browsers)"]
    admins["Open WebUI<br/>administrators"]

    subgraph openllm["OpenLLM (namespace openllm)"]
        subgraph owui["Open WebUI deployment"]
            gate["ALTCHA gate<br/>(NGINX sidecar)"]
            openwebui["Open WebUI<br/>+ gate, registration and<br/>cleanup Event Functions"]
        end
        redis[("Redis")]

        subgraph wat["whale-auth-tools"]
            api["API<br/>(FastAPI)"]
            db[("SQLite")]
            dash["Submissions dashboard<br/>(Streamlit)"]
        end
    end

    users --> gate --> openwebui
    openwebui -- "ALTCHA challenge / verify,<br/>questionnaire, delete on<br/>account deletion" --> api
    openwebui -- "clearance" --> redis
    api --> db

    admins -- "/whale-dashboard" --> dash
    dash -- "read submissions" --> api
    dash -- "is admin?, accounts,<br/>approve pending" --> openwebui
```

## How it fits together

- **whale-auth-tools** is a small internal service with three parts: a
  token-protected **API** that issues and verifies ALTCHA challenges and stores
  registration questionnaires, a **SQLite** database for those questionnaires,
  and a **dashboard** for browsing them and approving accounts.
- **Service-wide ALTCHA.** Every incoming browser must solve an ALTCHA
  proof-of-work challenge before reaching Open WebUI. An NGINX sidecar in front
  of Open WebUI shows a “Checking your browser” page; Open WebUI's gate Event
  Function gets and verifies the challenge through this API, then keeps the
  browser's clearance in Redis. Signup and signin always require clearance.
- **Registration.** When someone registers, Open WebUI's registration Event
  Function shows the questionnaire, submits the answers to this API, and the
  new account waits as `pending` until an administrator approves it. The
  answers carry the account's ID, and when the account is deleted in Open WebUI
  a cleanup Event Function asks this API to delete them.
- **Dashboard.** Served under `/whale-dashboard/` on Open WebUI's hostname, it
  admits only Open WebUI administrators and reads submissions through the API.
  It shows each submission's account status and lets administrators approve
  pending accounts. It does this through Open WebUI's own API with the
  administrator's session, so Open WebUI checks and records each approval.
- **Boundaries.** Only Open WebUI and the dashboard call the API, inside the
  cluster, with a shared API token. The ALTCHA signing secrets stay in this
  service. It does not create users or touch Open WebUI's database; account
  approvals go through Open WebUI's API.
