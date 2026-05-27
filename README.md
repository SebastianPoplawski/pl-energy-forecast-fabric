# pl-energy-forecast-fabric

Daily-refreshed analytics pipeline on Microsoft Fabric that ingests Polish day-ahead electricity prices from the [PSE API](https://api.raporty.pse.pl), transforms data through a Bronze/Silver/Gold lakehouse, runs a linear regression baseline + Monte Carlo simulation, and surfaces results in a Power BI report.

**Status:** Work in progress — building toward v1 over 4 weekends.

**Design docs:** [API characterization](docs/PSE-API-NOTES.md) · [Architecture decisions](docs/architecture.md)

## Build progress

| Weekend | Scope | Status |
|---|---|---|
| W1 | Ingestion: Function + Bronze layer | 🚧 in progress |
| W2 | Transforms: Bronze → Silver → Gold | — |
| W3 | Linear baseline + Monte Carlo | — |
| W4 | Power BI dashboard + README polish | — |

### W1 progress

- [x] Project structure (`src/`, `docs/`, `infra/`, `notebooks/`)
- [x] PSE API characterized (`docs/PSE-API-NOTES.md`)
- [x] Architecture rule: temporal feature discipline (`docs/architecture.md`)
- [x] `src/ingestion/pse_client.py` — typed HTTP client, retries, pagination
- [x] `src/ingestion/config.py` — env-var loader with fail-fast validation
- [ ] `src/ingestion/onelake_writer.py` — OneLake Bronze writer
- [ ] `src/ingestion/observability.py` — structured logging
- [ ] `src/ingestion/function_app.py` — timer trigger orchestration
- [ ] `host.json`, `requirements.txt`, `local.settings.json.example`
- [ ] `src/ingestion/README.md` — operations runbook
- [ ] First end-to-end local run with `func start`
- [ ] Deploy to Azure, verify timer fires

## Architecture

```mermaid
flowchart LR
    subgraph EXT[External]
        PSE[PSE API<br/>api.raporty.pse.pl]
    end
    subgraph AZ[Azure]
        FUNC[Azure Function<br/>Python 3.11<br/>Timer: daily 13:35 UTC<br/>= 14:35 CET / 15:35 CEST]
        KV[Key Vault]
        AI[Application Insights]
        UAMI[User-Assigned<br/>Managed Identity]
    end
    subgraph FAB[Microsoft Fabric Workspace]
        BRONZE[(Bronze<br/>raw JSON)]
        SILVER[(Silver<br/>typed Delta)]
        GOLD[(Gold<br/>features + predictions<br/>+ Monte Carlo bands)]
        NB[Notebook<br/>PySpark + scikit-learn + numpy]
        SM[Semantic Model<br/>Direct Lake]
        RPT[Power BI Report]
    end

    PSE -- GET day-ahead prices --> FUNC
    FUNC -- write JSON --> BRONZE
    KV -- config / secrets --> FUNC
    UAMI -- auth to KV + OneLake --> FUNC
    BRONZE --> NB
    NB -- typed Delta --> SILVER
    NB -- features + predictions --> GOLD
    GOLD --> SM
    SM --> RPT
```

## Stack

- **Ingestion:** Azure Function (Python 3.11, Flex Consumption, timer trigger: daily 13:35 UTC = 14:35 CET / 15:35 CEST)
- **Storage:** Microsoft Fabric Lakehouse (Bronze / Silver / Gold)
- **Transforms & ML:** Fabric Notebook (PySpark, scikit-learn, numpy)
- **Visualization:** Power BI via Direct Lake
- **IaC:** Bicep
- **Auth:** Managed Identity + Key Vault references, no hardcoded secrets

## Repository structure

```
pl-energy-forecast-fabric/
├── infra/                # Bicep IaC
├── src/
│   ├── ingestion/        # Azure Function code
│   ├── transforms/       # Fabric notebooks (exported as .py)
│   └── ml/               # Model training, Monte Carlo simulation
├── notebooks/            # Exploratory work
├── docs/                 # Architecture, design decisions
└── README.md
```

## Reference projects

This project was inspired by and benchmarks against:

- [PaulHex6/PSE-API](https://github.com/PaulHex6/PSE-API) — Streamlit reference for PSE API consumption
- [piekarsky/Short-Term-Electricity-Price-Forecasting](https://github.com/piekarsky/Short-Term-Electricity-Price-Forecasting-at-the-Polish-Day-Ahead-Market) — feature engineering reference
- [jeslago/epftoolbox](https://github.com/jeslago/epftoolbox) — peer-reviewed electricity price forecasting benchmark

## License

MIT