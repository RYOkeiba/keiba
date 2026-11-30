import { useState } from "react";
import { loadSupplementMaster, loadUpgradeMaster, purchaseSupplement, purchaseUpgrade } from "../engine";
import type { GameState } from "../engine";

interface ShopProps {
  gameState: GameState;
  onUpdateState: (next: GameState) => void;
}

export function Shop({ gameState, onUpdateState }: ShopProps) {
  const upgradeMaster = loadUpgradeMaster();
  const supplementMaster = loadSupplementMaster();
  const [message, setMessage] = useState<string | null>(null);

  function buyUpgrade(categoryId: string, targetTier: number) {
    const { economy, result } = purchaseUpgrade(gameState.economy, categoryId, targetTier);
    if (result.success) {
      onUpdateState({ ...gameState, economy });
      setMessage(null);
    } else {
      setMessage(result.reason ?? "購入できませんでした");
    }
  }

  function buySupplement(supplementId: string) {
    const { economy, result } = purchaseSupplement(gameState.economy, supplementId, 1);
    if (result.success) {
      onUpdateState({ ...gameState, economy });
      setMessage(null);
    } else {
      setMessage(result.reason ?? "購入できませんでした");
    }
  }

  return (
    <div className="panel">
      <div className="stat-row">
        <div className="stat-chip">
          <span className="stat-chip__label">所持金</span>
          <span className="stat-chip__value">¥{gameState.economy.moneyYen.toLocaleString()}</span>
        </div>
      </div>
      {message && <p className="warn-text">{message}</p>}

      <h3 className="section-title">アップグレード</h3>
      {upgradeMaster.categories.map((category) => {
        const currentTier = gameState.economy.ownedUpgradeTiers[category.id] ?? 0;
        const current = category.tiers.find((t) => t.tier === currentTier)!;
        const next = category.tiers.find((t) => t.tier === currentTier + 1);
        return (
          <div className="shop-card" key={category.id}>
            <div className="shop-card__title">{category.name}</div>
            <div className="shop-card__current">現在: {current.name}</div>
            {next ? (
              <div className="shop-card__next">
                <span>
                  次: {next.name} (¥{next.costYen.toLocaleString()})
                </span>
                <button
                  type="button"
                  className="primary-btn"
                  disabled={gameState.economy.moneyYen < next.costYen}
                  onClick={() => buyUpgrade(category.id, next.tier)}
                >
                  購入
                </button>
              </div>
            ) : (
              <div className="shop-card__next muted">最高tierです</div>
            )}
          </div>
        );
      })}

      <h3 className="section-title">サプリメント</h3>
      {supplementMaster.supplements.map((supplement) => {
        const stock = gameState.economy.supplementInventory[supplement.id] ?? 0;
        return (
          <div className="shop-card" key={supplement.id}>
            <div className="shop-card__title">
              {supplement.name} <span className="muted">(在庫{stock})</span>
            </div>
            <div className="shop-card__next">
              <span>¥{(supplement.priceYen ?? 0).toLocaleString()} / 個</span>
              <button
                type="button"
                className="primary-btn"
                disabled={gameState.economy.moneyYen < (supplement.priceYen ?? 0)}
                onClick={() => buySupplement(supplement.id)}
              >
                1個購入
              </button>
            </div>
            {supplement.notes && <p className="muted small">{supplement.notes}</p>}
          </div>
        );
      })}
    </div>
  );
}
