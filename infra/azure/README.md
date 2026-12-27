# Deploying to Azure

The same two containers (`app`, `mcp`) run on **Azure Container Apps**; the database moves to **Azure Database for
PostgreSQL Flexible Server** (version 16).

| Local (Docker) | Azure |
| --- | --- |
| `db` (postgres:16) | Azure Database for PostgreSQL Flexible Server, private access |
| `app`, `mcp` | Azure Container Apps (one environment, `mcp` internal ingress only) |
| `.env` | Container Apps secrets, or Key Vault references |
| `audit_logs` volume | Azure Files share mounted at `/app/logs` |
| Loki + Alloy + Grafana | Same containers in Container Apps, or Azure Managed Grafana |
| Langfuse | Langfuse Cloud free tier, or the same compose on a VM |

## Steps

```bash
RG=sentineldb-rg; LOC=uksouth; ACR=sentineldbacr$RANDOM
az group create -n $RG -l $LOC
az acr create -g $RG -n $ACR --sku Basic
az acr build -r $ACR -t sentineldb:1.0 .

az postgres flexible-server create -g $RG -n sentineldb-pg --version 16 --tier Burstable \
  --sku-name Standard_B1ms --admin-user pgadmin --admin-password '<strong password>' --public-access None
# Load db/01..06*.sql with psql as pgadmin, then set the ai_reader and sentinel_app passwords.

az containerapp env create -g $RG -n sentineldb-env -l $LOC
az containerapp create -g $RG -n sentineldb-mcp --environment sentineldb-env \
  --image $ACR.azurecr.io/sentineldb:1.0 --registry-server $ACR.azurecr.io \
  --command python --args "-m sentineldb.server --transport http --host 0.0.0.0 --port 8001" \
  --target-port 8001 --ingress internal --secrets ai-url='<AI_DATABASE_URL>' mcp-token='<MCP_TOKEN>' \
  --env-vars AI_DATABASE_URL=secretref:ai-url MCP_TOKEN=secretref:mcp-token MCP_ALLOWED_HOSTS=sentineldb-mcp
az containerapp create -g $RG -n sentineldb-app --environment sentineldb-env \
  --image $ACR.azurecr.io/sentineldb:1.0 --registry-server $ACR.azurecr.io \
  --target-port 8000 --ingress external \
  --secrets openai='<key>' ai-url='<AI_DATABASE_URL>' app-url='<APP_DATABASE_URL>' jwt='<SECRET_KEY>' mcp-token='<MCP_TOKEN>' \
  --env-vars OPENAI_API_KEY=secretref:openai AI_DATABASE_URL=secretref:ai-url \
             APP_DATABASE_URL=secretref:app-url SECRET_KEY=secretref:jwt COOKIE_SECURE=true \
             MCP_URL=http://sentineldb-mcp/mcp MCP_TOKEN=secretref:mcp-token
```

Use `sslmode=require` in the database URLs on Azure. Keep the MCP server on internal ingress: the web app is the only
thing that should reach it.
