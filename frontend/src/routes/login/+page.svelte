<script lang="ts">
  import { goto } from '$app/navigation';
  import { auth } from '$lib/api';
  import { to } from '$lib/route';

  let email = $state('');
  let password = $state('');
  let error = $state('');
  let loading = $state(false);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    error = '';
    loading = true;
    try {
      await auth.login(email.trim(), password);
      await goto(to('/'));
    } catch (err) {
      error = err instanceof Error ? err.message : '登录失败';
    } finally {
      loading = false;
    }
  }
</script>

<div class="login-wrap">
  <form class="card" onsubmit={submit}>
    <h1>Ontic</h1>
    <p class="sub">知本 · 基于本体技术的企业知识库管理平台</p>

    <label>
      <span>邮箱</span>
      <input type="email" bind:value={email} required autocomplete="username" placeholder="you@example.com" />
    </label>

    <label>
      <span>密码</span>
      <input type="password" bind:value={password} required autocomplete="current-password" placeholder="••••••••" />
    </label>

    {#if error}
      <p class="error">{error}</p>
    {/if}

    <button type="submit" disabled={loading}>
      {loading ? '登录中…' : '登录'}
    </button>
  </form>
</div>

<style>
  .login-wrap {
    min-height: 100vh;
    display: flex;
    align-items: center;
    justify-content: center;
    background: linear-gradient(160deg, #1e293b 0%, #0f172a 100%);
    padding: 1.5rem;
  }

  .card {
    width: 100%;
    max-width: 380px;
    background: #fff;
    border-radius: 14px;
    padding: 2rem;
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.35);
    display: flex;
    flex-direction: column;
    gap: 1rem;
  }

  h1 {
    margin: 0;
    font-size: 1.6rem;
    letter-spacing: 0.02em;
  }

  .sub {
    margin: 0;
    color: #6b7280;
    font-size: 0.9rem;
  }

  label {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    font-size: 0.85rem;
    color: #374151;
  }

  input {
    padding: 0.65rem 0.75rem;
    border: 1px solid #d1d5db;
    border-radius: 8px;
    font-size: 0.95rem;
    font-family: inherit;
  }

  input:focus {
    outline: none;
    border-color: #4f46e5;
    box-shadow: 0 0 0 3px rgba(79, 70, 229, 0.15);
  }

  .error {
    margin: 0;
    color: #dc2626;
    font-size: 0.85rem;
    background: #fef2f2;
    border: 1px solid #fecaca;
    border-radius: 8px;
    padding: 0.5rem 0.75rem;
  }

  button {
    padding: 0.7rem;
    border: none;
    border-radius: 8px;
    background: #4f46e5;
    color: #fff;
    font-size: 0.95rem;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.15s ease;
  }

  button:hover:not(:disabled) {
    background: #4338ca;
  }

  button:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
</style>
