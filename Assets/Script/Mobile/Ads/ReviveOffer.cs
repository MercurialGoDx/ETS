#if PLATFORM_MOBILE
using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.Localization.Components;
using UnityEngine.Localization.Settings;
using UnityEngine.UI;

/// <summary>
/// Кнопка «Продолжить» на экране поражения: после ролика за награду башня возвращается
/// в бой с полным здоровьем, а враги откатываются от неё. Один раз за забег.
///
/// Кнопка — копия «Статистики» на той же панели (тот же шрифт и отклик), с главным
/// оранжевым спрайтом и значком ролика. Сцену не трогаем — всё собирается в рантайме.
/// </summary>
public class ReviveOffer : MonoBehaviour
{
    private const float ReviveHealthFraction = 1f;
    // Ближний бой бьёт с 2,5, дальний — с 10; враги появляются в 18–20 от башни.
    private const float PushBackDistance = 16f;
    private const float PushBackSeconds = 0.6f;
    private const float ButtonStep = 85f;

    private PlayerHealth playerHealth;
    private GameOverController gameOver;
    private Button continueButton;
    private bool usedThisRun;
    private bool showing;

    private void Start()
    {
        playerHealth = FindFirstObjectByType<PlayerHealth>(FindObjectsInactive.Include);
        gameOver = FindFirstObjectByType<GameOverController>(FindObjectsInactive.Include);
        if (playerHealth == null || gameOver == null || gameOver.Panel == null)
        {
            Debug.LogWarning("[Ads] PlayerHealth или экран поражения не найдены — продолжения за рекламу не будет.");
            enabled = false;
            return;
        }

        BuildButton();
        playerHealth.OnDied += OnPlayerDied;
    }

    private void OnDestroy()
    {
        if (playerHealth != null)
            playerHealth.OnDied -= OnPlayerDied;
    }

    private void Update()
    {
        AdsService.Tick();

        // Ролик мог догрузиться, пока экран поражения уже открыт.
        if (showing && continueButton != null)
            continueButton.interactable = AdsService.IsRewardedReady;
    }

    private void OnPlayerDied()
    {
        AdsService.MarkRunEnded();

        showing = !usedThisRun && continueButton != null;
        if (continueButton != null)
        {
            continueButton.gameObject.SetActive(showing);
            continueButton.interactable = AdsService.IsRewardedReady;
        }
    }

    private void OnContinueClicked()
    {
        continueButton.interactable = false;
        showing = false;
        AdsService.ShowRewarded(earned =>
        {
            if (earned)
            {
                Revive();
                return;
            }

            showing = true;
            continueButton.interactable = AdsService.IsRewardedReady;
        });
    }

    private void Revive()
    {
        usedThisRun = true;
        continueButton.gameObject.SetActive(false);
        AdsService.CancelRunEnded();

        gameOver.HideGameOver();
        playerHealth.Revive(ReviveHealthFraction);

        if (EnemyManager.Instance != null)
        {
            var enemies = new List<Enemy>();
            EnemyManager.Instance.GetActiveEnemies(enemies);
            Vector3 center = playerHealth.transform.position;
            foreach (Enemy enemy in enemies)
                enemy.PushBackForRevive(center, PushBackDistance, PushBackSeconds);
        }

        GameStateManager.Instance.SetState(GameState.Playing);
        FirebaseServices.LogEvent("revive");
    }

    // ===================== КНОПКА =====================

    private void BuildButton()
    {
        Button template = FindTemplateButton(gameOver.Panel.transform);
        if (template == null)
        {
            Debug.LogWarning("[Ads] На экране поражения нет кнопки-образца — продолжения за рекламу не будет.");
            return;
        }

        var templateRect = (RectTransform)template.transform;
        GameObject clone = Instantiate(template.gameObject, templateRect.parent, false);
        clone.name = "MobileContinueButton";
        foreach (var localized in clone.GetComponentsInChildren<LocalizedTMP>(true))
            Destroy(localized);
        foreach (var localized in clone.GetComponentsInChildren<LocalizeStringEvent>(true))
            Destroy(localized);

        continueButton = clone.GetComponent<Button>();
        continueButton.onClick = new Button.ButtonClickedEvent();
        continueButton.onClick.AddListener(OnContinueClicked);

        // Продолжение — главное действие экрана: встаёт на место «Статистики»,
        // остальные кнопки сдвигаются вниз на шаг.
        var rect = (RectTransform)clone.transform;
        rect.anchoredPosition = templateRect.anchoredPosition;
        rect.sizeDelta = new Vector2(templateRect.sizeDelta.x * 1.25f, templateRect.sizeDelta.y * 1.1f);
        foreach (RectTransform sibling in templateRect.parent)
        {
            if (sibling != rect && sibling.GetComponent<Button>() != null
                && sibling.anchoredPosition.y <= templateRect.anchoredPosition.y + 1f)
                sibling.anchoredPosition -= new Vector2(0f, ButtonStep);
        }

        MobileUiSprites sprites = MobileUiSprites.Instance;
        var image = clone.GetComponent<Image>();
        if (sprites != null && sprites.mainButton != null && image != null)
            image.sprite = sprites.mainButton;

        TMP_Text label = clone.GetComponentInChildren<TMP_Text>(true);
        if (label != null)
        {
            label.text = ContinueText();
            var labelRect = label.rectTransform;
            labelRect.offsetMin = new Vector2(labelRect.offsetMin.x + rect.sizeDelta.y * 0.55f, labelRect.offsetMin.y);
        }

        if (sprites != null && sprites.adIcon != null)
        {
            var icon = new GameObject("AdIcon", typeof(RectTransform), typeof(Image)).GetComponent<RectTransform>();
            icon.SetParent(rect, false);
            icon.anchorMin = new Vector2(0f, 0.5f);
            icon.anchorMax = new Vector2(0f, 0.5f);
            icon.pivot = new Vector2(0f, 0.5f);
            float iconSize = rect.sizeDelta.y * 0.7f;
            icon.sizeDelta = new Vector2(iconSize, iconSize);
            icon.anchoredPosition = new Vector2(rect.sizeDelta.y * 0.2f, 0f);
            var iconImage = icon.GetComponent<Image>();
            iconImage.sprite = sprites.adIcon;
            iconImage.raycastTarget = false;
        }

        clone.SetActive(false);
    }

    /// <summary>Верхняя из кнопок экрана поражения («Статистика»).</summary>
    private static Button FindTemplateButton(Transform panel)
    {
        Button best = null;
        foreach (Transform child in panel)
        {
            var button = child.GetComponent<Button>();
            if (button == null)
                continue;
            if (best == null || ((RectTransform)child).anchoredPosition.y > ((RectTransform)best.transform).anchoredPosition.y)
                best = button;
        }
        return best;
    }

    private static string ContinueText()
    {
        string code = LocalizationSettings.SelectedLocale != null
            ? LocalizationSettings.SelectedLocale.Identifier.Code
            : "en";
        if (code.StartsWith("ru")) return "Продолжить";
        if (code.StartsWith("de")) return "Weiter";
        if (code.StartsWith("es")) return "Continuar";
        if (code.StartsWith("fr")) return "Continuer";
        if (code.StartsWith("pt")) return "Continuar";
        if (code.StartsWith("ja")) return "続ける";
        if (code.StartsWith("ko")) return "계속하기";
        if (code.StartsWith("zh")) return "继续";
        return "Continue";
    }
}
#endif
