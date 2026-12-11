<template>
  <section class="weigh-panel" data-testid="weigh-batch-panel">
    <header class="weigh-head">
      <div>
        <h3>同车分田批量结清</h3>
        <p class="page-desc">
          按车趟汇总各田实称重量，提交后生成实收结清联。仍待确认的田块会列出等待原因。
        </p>
      </div>
      <form class="weigh-query" @submit.prevent="loadLedger">
        <label>
          <span>车辆编号</span>
          <input v-model="truck" data-testid="settle-truck" placeholder="如 16" required />
        </label>
        <label>
          <span>趟次</span>
          <input v-model="trip" data-testid="settle-trip" placeholder="留空表示全部趟次" />
        </label>
        <button class="btn" data-testid="load-ledger" type="submit">读取账本</button>
      </form>
    </header>

    <p v-if="message" class="weigh-message" :data-ok="String(ok)" data-testid="settle-message">
      {{ message }}
    </p>
    <p v-if="errorMessage" class="error-text" data-testid="settle-error">{{ errorMessage }}</p>

    <div v-if="groups.length" class="table-scroll">
      <table class="data-table" data-testid="ledger-table">
        <thead>
          <tr>
            <th>趟次</th>
            <th>田块</th>
            <th>状态</th>
            <th>当前称重合计公斤</th>
            <th>已计入实收公斤</th>
            <th>结清单号</th>
            <th>本次实称重量公斤</th>
            <th>凭据</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="group in groups"
            :key="`${group.趟次}-${group.田块编号}`"
            :data-testid="`ledger-${group.趟次}-${group.田块编号}`"
            :data-state="group.状态"
          >
            <td>{{ group.趟次 || '—' }}</td>
            <td>{{ group.田块编号 }}</td>
            <td>{{ group.状态 }}</td>
            <td>{{ group.当前称重合计公斤 ?? '—' }}</td>
            <td>{{ group.实收重量公斤 ?? '—' }}</td>
            <td>{{ group.结清单号.length ? group.结清单号.join('、') : '—' }}</td>
            <td>
              <input
                v-model="inputWeights[`${group.趟次}-${group.田块编号}`]"
                :disabled="group.状态 === '已结清'"
                :data-testid="`settle-weight-${group.趟次}-${group.田块编号}`"
              />
            </td>
            <td class="weigh-evidence">{{ group.凭据 }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="groups.length" class="weigh-actions">
      <button class="btn primary" data-testid="submit-settle" type="button" :disabled="submitting" @click="submitBatch">
        {{ submitting ? '提交中…' : '提交批量结清' }}
      </button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'

import { loadWeighLedger, settleWeighBatch } from '@/api/backend-service'

type LedgerGroup = {
  趟次: string
  田块编号: string
  状态: string
  当前称重合计公斤: number | null
  实收重量公斤: number | null
  结清单号: string[]
  凭据: string
}

const truck = ref('16')
const trip = ref('')
const groups = ref<LedgerGroup[]>([])
const inputWeights = reactive<Record<string, string>>({})
const message = ref('')
const ok = ref(false)
const errorMessage = ref('')
const submitting = ref(false)

async function loadLedger() {
  errorMessage.value = ''
  message.value = ''
  try {
    const payload = await loadWeighLedger(truck.value.trim(), trip.value.trim() || undefined)
    groups.value = (payload.田块 as LedgerGroup[]) || []
    for (const group of groups.value) {
      const key = `${group.趟次}-${group.田块编号}`
      inputWeights[key] = group.状态 === '可结清'
        ? String(group.当前称重合计公斤 ?? '')
        : ''
    }
    ok.value = Boolean(payload.可全部收完)
    message.value = String(payload.汇总说明 || '')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '账本读取失败'
  }
}

async function submitBatch() {
  submitting.value = true
  errorMessage.value = ''
  try {
    const fields = groups.value
      .filter((group) => group.状态 !== '已结清')
      .map((group) => {
        const key = `${group.趟次}-${group.田块编号}`
        const value = String(inputWeights[key] ?? '').trim()
        return {
          趟次: group.趟次,
          田块编号: group.田块编号,
          实称重量公斤: value === '' ? undefined : value,
        }
      })
    const payload = await settleWeighBatch({
      车辆编号: truck.value.trim(),
      趟次: trip.value.trim() || undefined,
      田块: fields,
      操作人: '产量员',
    })
    ok.value = Boolean(payload.ok)
    message.value = String(payload.message || '')
    groups.value = ((payload.账本 as Record<string, unknown>)?.田块 as LedgerGroup[]) || groups.value
    for (const group of groups.value) {
      if (group.状态 === '已结清') inputWeights[`${group.趟次}-${group.田块编号}`] = ''
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量结清提交失败'
  } finally {
    submitting.value = false
  }
}
</script>
