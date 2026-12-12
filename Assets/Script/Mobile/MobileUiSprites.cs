using UnityEngine;

/// <summary>
/// Спрайты мобильного HUD. Круглая кнопка и красный крестик есть в наборе UI игры, но сцена
/// их не использует, поэтому в сборку они попадают только через эту ссылку из Resources.
/// Ассет собирает <c>ETS.Mobile.Editor.MobileContentSetup</c>.
/// </summary>
public class MobileUiSprites : ScriptableObject
{
    public const string ResourcePath = "MobileUI/MobileUiSprites";

    public Sprite roundButton;
    public Sprite closeButton;
    public Sprite mainButton;
    public Sprite pauseIcon;
    public Sprite bagIcon;
    public Sprite adIcon;

    private static MobileUiSprites loaded;

    public static MobileUiSprites Instance
    {
        get
        {
            if (loaded == null)
                loaded = Resources.Load<MobileUiSprites>(ResourcePath);
            return loaded;
        }
    }
}
