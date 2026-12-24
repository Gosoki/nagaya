/**
 * 「记入账」上面那个消费税小算盘。只算给人看，不进账。
 *
 * 全程整数：1.08 在浮点里不是 1.08，乘出来差一丝，舍去尾数时就少掉 1 円。
 */
export type TaxRounding = 'floor' | 'round' | 'ceil'

/** 税前价 → 税后价（円）。`rate` 是百分数的整数，8 ＝ 8% */
export function withTax(price: number, rate: number, rounding: TaxRounding): number {
  const hundredths = price * (100 + rate)
  const rest = hundredths % 100
  const yen = (hundredths - rest) / 100
  const up = rounding === 'ceil' ? rest > 0 : rounding === 'round' && rest >= 50
  return up ? yen + 1 : yen
}
