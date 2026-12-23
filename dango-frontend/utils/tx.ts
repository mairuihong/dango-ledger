import { t } from '@/i18n/index'
import { formatCents } from '@/utils/money.uts'

/** 流水展示字段统一出口：列表行与明细卡共用同一套取值，避免两端各算一份对不上 */

export function txType(tx: any): string {
	const value = tx != null ? tx.type : null
	return value != null ? value.toString() : ''
}

export function txIcon(tx: any): string {
	const icon = tx != null ? tx.category_icon : null
	if (icon != null && icon.toString() !== '') return icon.toString()
	return txType(tx) == 'transfer' ? '🔁' : '🍡'
}

export function txTitle(tx: any): string {
	if (txType(tx) == 'transfer') return t('index.transfer')
	const i18nKey = tx != null ? tx.category_i18n_key : null
	if (i18nKey != null && i18nKey.toString() !== '') return t('category.' + i18nKey.toString())
	const name = tx != null ? tx.category_name : null
	return name != null && name.toString() !== '' ? name.toString() : t('index.uncategorized')
}

export function txAccountText(tx: any): string {
	if (txType(tx) == 'transfer') {
		const from = tx != null && tx.account_name != null ? tx.account_name.toString() : ''
		const to = tx != null && tx.to_account_name != null ? tx.to_account_name.toString() : ''
		return from + ' → ' + to
	}
	const name = tx != null ? tx.account_name : null
	return name != null && name.toString() !== '' ? name.toString() : t('list.unboundAccount')
}

/** 副标题只放备注：账户统一放在金额下方，所有列表保持一致 */
export function txNote(tx: any): string {
	const note = tx != null ? tx.note : null
	return note != null ? note.toString() : ''
}

export function txAmountText(tx: any): string {
	const cents = tx != null && tx.amount != null ? (tx.amount as number) : 0
	if (txType(tx) == 'income') return '+' + formatCents(cents)
	if (txType(tx) == 'expense') return '-' + formatCents(cents)
	return formatCents(cents)
}

export function txAmountTone(tx: any): string {
	if (txType(tx) == 'income') return 'income'
	if (txType(tx) == 'expense') return 'expense'
	return 'transfer'
}

/**
 * 图标底色跟分类走，不跟收支方向走：分类页/记账页按一级分类在同类里的位置轮换六色，
 * 账单行必须用同一套索引，否则所有支出都会落成同一个红色。
 * 找不到分类（离线、未加载字典、转账）时才退回按收支方向着色。
 */
export function txTone(tx: any, categories: any[] = []): string {
	if (txType(tx) == 'transfer') return 'tone-transfer'
	const categoryId = tx != null && tx.category_id != null ? tx.category_id.toString() : ''
	if (categoryId !== '') {
		let target: any = null
		for (let index = 0; index < categories.length; index++) {
			const item = categories[index]
			if (item != null && item.id == categoryId) {
				target = item
				break
			}
		}
		if (target != null) {
			const parentId = target.parent_id
			if (parentId != null && parentId.toString() !== '') {
				for (let index = 0; index < categories.length; index++) {
					const item = categories[index]
					if (item != null && item.id == parentId) {
						target = item
						break
					}
				}
			}
			const kind = target.kind != null ? target.kind.toString() : ''
			let toneIndex = 0
			for (let index = 0; index < categories.length; index++) {
				const item = categories[index]
				if (item == null) continue
				const itemParent = item.parent_id
				if (itemParent != null && itemParent.toString() !== '') continue
				const itemKind = item.kind != null ? item.kind.toString() : ''
				if (itemKind != kind) continue
				if (item.id == target.id) return 'tone-' + (toneIndex % 6).toString()
				toneIndex++
			}
		}
	}
	if (txType(tx) == 'income') return 'tone-income'
	return 'tone-expense'
}

export function txTypeLabel(tx: any): string {
	const value = txType(tx)
	if (value == 'income') return t('list.typeIncome')
	if (value == 'transfer') return t('list.typeTransfer')
	return t('list.typeExpense')
}

function pad2(value: number): string {
	return value < 10 ? '0' + value.toString() : value.toString()
}

/** 发生时间按本地时区展示为 YYYY-MM-DD HH:mm */
export function txDateText(tx: any): string {
	const raw = tx != null && tx.occurred_at != null ? tx.occurred_at.toString() : ''
	if (raw === '') return ''
	try {
		const date = new Date(raw)
		const stamp = date.getTime()
		if (isNaN(stamp)) return raw
		return date.getFullYear().toString() + '-' + pad2(date.getMonth() + 1) + '-' + pad2(date.getDate()) +
			' ' + pad2(date.getHours()) + ':' + pad2(date.getMinutes())
	} catch (error) {
		return raw
	}
}
