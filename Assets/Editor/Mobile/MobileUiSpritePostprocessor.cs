using UnityEditor;

namespace ETS.Mobile.Editor
{
    /// <summary>Картинки из Assets/Resources/MobileUI импортируются как спрайты интерфейса.</summary>
    public class MobileUiSpritePostprocessor : AssetPostprocessor
    {
        private void OnPreprocessTexture()
        {
            if (!assetPath.StartsWith("Assets/Resources/MobileUI/"))
                return;

            var importer = (TextureImporter)assetImporter;
            importer.textureType = TextureImporterType.Sprite;
            importer.spriteImportMode = SpriteImportMode.Single;
            importer.alphaIsTransparency = true;
            importer.mipmapEnabled = false;
        }
    }
}
