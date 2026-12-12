using UnityEngine;
using UnityEngine.UI;

/// <summary>
/// Разовые правки готовых объектов сцены под телефон. Сцену не редактируем (docs/Git.md),
/// поэтому всё делается после её загрузки, по именам объектов из MainScene.
/// Если объект переименуют, правка молча не применится — об этом пишем в лог.
/// </summary>
public static class MobileSceneTweaks
{
    private const string DiscordButtonName = "Discord";
    private const string StartButtonName = "StartGame";
    private const string JournalStatButtonName = "Journal_Sel_Stat";
    private const string JournalWeaponsButtonName = "Journal_Sel_Weapons";
    private const string JournalUpgradesButtonName = "Journal_Sel_Upgrades";
    private const float RunTimeTopInset = 8f;

    public static void Apply(Canvas gameCanvas)
    {
        RemoveDiscordButton();
        HighlightStartButton();
        KeepTwoJournalSections();
        MoveRunTimeToTop(gameCanvas);
    }

    /// <summary>
    /// Ссылка на Discord уводит игрока из игры во внешнее приложение. Кнопки ниже неё
    /// поднимаются на её место, чтобы в столбце меню не осталось дыры.
    /// </summary>
    private static void RemoveDiscordButton()
    {
        var discord = FindRect(DiscordButtonName);
        if (discord == null)
            return;

        float freedY = discord.anchoredPosition.y;
        float step = 0f;
        RectTransform below = null;
        foreach (RectTransform sibling in discord.parent)
        {
            if (sibling == discord || !sibling.gameObject.activeSelf || sibling.GetComponent<Button>() == null)
                continue;
            float y = sibling.anchoredPosition.y;
            if (y < freedY && (below == null || y > below.anchoredPosition.y))
                below = sibling;
        }

        discord.gameObject.SetActive(false);
        if (below != null)
        {
            step = freedY - below.anchoredPosition.y;
            foreach (RectTransform sibling in discord.parent)
            {
                if (sibling.GetComponent<Button>() != null && sibling.anchoredPosition.y < freedY)
                    sibling.anchoredPosition += new Vector2(0f, step);
            }
        }
    }

    /// <summary>«Начать игру» — главное действие меню, ему главный оранжевый спрайт.</summary>
    private static void HighlightStartButton()
    {
        var start = FindRect(StartButtonName);
        var sprites = MobileUiSprites.Instance;
        if (start == null || sprites == null || sprites.mainButton == null)
            return;

        var image = start.GetComponent<Image>();
        if (image != null)
            image.sprite = sprites.mainButton;
    }

    /// <summary>
    /// В книге остаются «Оружие» и «Улучшения»: «Параметры» на телефоне дублируют
    /// статистику и третий пункт делал кнопки мельче. Две кнопки встают симметрично
    /// относительно середины прежнего столбца.
    /// </summary>
    private static void KeepTwoJournalSections()
    {
        var stats = FindRect(JournalStatButtonName);
        var weapons = FindRect(JournalWeaponsButtonName);
        var upgrades = FindRect(JournalUpgradesButtonName);
        if (stats == null || weapons == null || upgrades == null)
            return;

        // Столбец, который занимали три кнопки, делим на три равных промежутка между двумя.
        float top = Mathf.Max(stats.anchoredPosition.y, Mathf.Max(weapons.anchoredPosition.y, upgrades.anchoredPosition.y));
        float bottom = Mathf.Min(stats.anchoredPosition.y, Mathf.Min(weapons.anchoredPosition.y, upgrades.anchoredPosition.y));
        float height = weapons.rect.height;
        float gap = (top - bottom - height) / 3f;

        stats.gameObject.SetActive(false);
        float weaponsY = top - gap;
        weapons.anchoredPosition = new Vector2(weapons.anchoredPosition.x, weaponsY);
        upgrades.anchoredPosition = new Vector2(upgrades.anchoredPosition.x, weaponsY - height - gap);
    }

    /// <summary>
    /// Время забега — главный счёт, по нему строится таблица. Внизу по центру его
    /// закрывали пальцы; в жанре счёт держат сверху по центру, над полем боя.
    /// </summary>
    private static void MoveRunTimeToTop(Canvas gameCanvas)
    {
        var timer = Object.FindFirstObjectByType<GameTimeUI>(FindObjectsInactive.Include);
        if (timer == null || timer.timeText == null || gameCanvas == null)
            return;

        var rect = timer.timeText.rectTransform;
        if (rect.parent != gameCanvas.transform)
            return;

        rect.anchorMin = new Vector2(0.5f, 1f);
        rect.anchorMax = new Vector2(0.5f, 1f);
        rect.pivot = new Vector2(0.5f, 1f);
        rect.anchoredPosition = new Vector2(0f, -RunTimeTopInset);
    }

    private static RectTransform FindRect(string objectName)
    {
        foreach (var rect in Object.FindObjectsByType<RectTransform>(FindObjectsInactive.Include, FindObjectsSortMode.None))
        {
            if (rect.name == objectName && rect.gameObject.scene.IsValid())
                return rect;
        }

        Debug.LogWarning($"[MobileSceneTweaks] Объект '{objectName}' не найден — правка пропущена.");
        return null;
    }
}
