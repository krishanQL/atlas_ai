# ============================================================
# ATLAS Enterprise AI — Frontend README
# ============================================================

## Setup

```bash
npm install
cp .env.example .env.local
# Edit .env.local with your credentials
npm run dev
```

The frontend runs on http://localhost:3000.

## Environment Variables

| Variable | Description | Required |
|---|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | Your Supabase project URL | Yes |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Supabase public anon key | Yes |
| `NEXT_PUBLIC_API_URL` | FastAPI backend URL | Yes |

**Never** put private credentials in `NEXT_PUBLIC_` variables.

## Build

```bash
npm run build
npm run start
```

## Deployment (Vercel)

1. Connect your repository to Vercel.
2. Set `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, `NEXT_PUBLIC_API_URL` in Vercel environment settings.
3. Set `NEXT_PUBLIC_API_URL` to your Render backend URL.
4. Deploy.
