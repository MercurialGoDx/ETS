using System;
using System.Reflection;
using UnityEditor;
using UnityEngine;

namespace ETS.Mobile.Editor
{
    /// <summary>
    /// Правки ассетов для мобильной версии, которые нельзя сделать текстом (CLAUDE.md):
    /// 1. Спрайты HUD: иконки из Assets/Resources/MobileUI и ассет-ссылка <see cref="MobileUiSprites"/>.
    /// 2. Слои террейна без металла и зеркальной гладкости — на телефоне они давали белые блики.
    /// 3. Мобильный URP с Opaque и Depth Texture — эффекты «Ударной волны», «Устрашения» и других
    ///    ударов из Free Slash VFX читают цвет и глубину сцены и без них рисовались на чёрном фоне.
    /// 4. AdMob: тестовый App ID и запрет плагину ставить второй EDM (он уже лежит в Assets с Firebase).
    /// Затем — разрешение Android-зависимостей (FirebaseSetup).
    ///
    ///   Unity.exe -batchmode -projectPath . -buildTarget Android -executeMethod ETS.Mobile.Editor.MobileContentSetup.ApplyCli
    /// </summary>
    public static class MobileContentSetup
    {
        private const string MobileUiFolder = "Assets/Resources/MobileUI";
        private const string SpritesAssetPath = MobileUiFolder + "/MobileUiSprites.asset";
        private const string UiSpritesFolder = "Assets/Texture/UI/new";
        private const string TerrainLayerFolder = "Assets/AssetStore/Idyllic Fantasy Nature/Terrain Layer";
        private const string MobilePipelinePath = "Assets/Settings/Mobile_RPAsset.asset";

        // Тестовый App ID Google. Перед релизом заменить на свой из консоли AdMob.
        private const string TestAdMobAndroidAppId = "ca-app-pub-3940256099942544~3347511713";

        [MenuItem("Tools/Android/Mobile: Apply Content Setup")]
        public static void Apply()
        {
            BuildSpritesAsset();
            FixTerrainLayers();
            EnableSceneTexturesOnMobilePipeline();
            ConfigureAdMob();
            AssetDatabase.SaveAssets();
        }

        public static void ApplyCli()
        {
            try
            {
                Apply();
                FirebaseSetup.Configure();
                EditorApplication.Exit(0);
            }
            catch (Exception e)
            {
                Debug.LogException(e);
                EditorApplication.Exit(1);
            }
        }

        private static void BuildSpritesAsset()
        {
            foreach (string guid in AssetDatabase.FindAssets("t:Texture2D", new[] { MobileUiFolder }))
                AssetDatabase.ImportAsset(AssetDatabase.GUIDToAssetPath(guid), ImportAssetOptions.ForceUpdate);

            var asset = AssetDatabase.LoadAssetAtPath<MobileUiSprites>(SpritesAssetPath);
            if (asset == null)
            {
                asset = ScriptableObject.CreateInstance<MobileUiSprites>();
                AssetDatabase.CreateAsset(asset, SpritesAssetPath);
            }

            asset.roundButton = LoadSprite(UiSpritesFolder + "/empty_button.png");
            asset.closeButton = LoadSprite(UiSpritesFolder + "/red_button.png");
            asset.mainButton = LoadSprite(UiSpritesFolder + "/active_button.png");
            asset.pauseIcon = LoadSprite(MobileUiFolder + "/icon_pause.png");
            asset.bagIcon = LoadSprite(MobileUiFolder + "/icon_bag.png");
            asset.adIcon = LoadSprite(MobileUiFolder + "/icon_ad.png");
            EditorUtility.SetDirty(asset);
            Debug.Log("[MobileContentSetup] Спрайты HUD собраны.");
        }

        private static Sprite LoadSprite(string path)
        {
            var sprite = AssetDatabase.LoadAssetAtPath<Sprite>(path);
            if (sprite == null)
                throw new InvalidOperationException("Нет спрайта " + path);
            return sprite;
        }

        private static void FixTerrainLayers()
        {
            foreach (string guid in AssetDatabase.FindAssets("t:TerrainLayer", new[] { TerrainLayerFolder }))
            {
                var layer = AssetDatabase.LoadAssetAtPath<TerrainLayer>(AssetDatabase.GUIDToAssetPath(guid));
                if (layer == null)
                    continue;

                // Металл 0,8–0,95 и гладкость из альфы диффуза превращали траву и дорогу в зеркало.
                layer.metallic = 0f;
                layer.smoothnessSource = TerrainLayerSmoothnessSource.Constant;
                layer.smoothness = 0f;
                EditorUtility.SetDirty(layer);
                Debug.Log($"[MobileContentSetup] Слой террейна {layer.name}: металл и гладкость сброшены.");
            }
        }

        private static void EnableSceneTexturesOnMobilePipeline()
        {
            var pipeline = AssetDatabase.LoadMainAssetAtPath(MobilePipelinePath);
            if (pipeline == null)
                throw new InvalidOperationException("Нет " + MobilePipelinePath);

            var so = new SerializedObject(pipeline);
            so.FindProperty("m_RequireOpaqueTexture").boolValue = true;
            so.FindProperty("m_RequireDepthTexture").boolValue = true;
            // Копия цвета сцены в половину разрешения — для искажений хватает, а полосу пропускания бережёт.
            so.FindProperty("m_OpaqueDownsampling").intValue = 1;
            so.ApplyModifiedPropertiesWithoutUndo();
            Debug.Log("[MobileContentSetup] Mobile URP: Opaque и Depth Texture включены.");
        }

        private static void ConfigureAdMob()
        {
            Type settingsType = Type.GetType("GoogleMobileAds.Editor.GoogleMobileAdsSettings, GoogleMobileAds.Editor");
            MethodInfo load = settingsType?.GetMethod("LoadInstance", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public);
            if (load == null)
                throw new InvalidOperationException("Плагин Google Mobile Ads не найден.");

            var settings = (UnityEngine.Object)load.Invoke(null, null);
            var so = new SerializedObject(settings);
            if (string.IsNullOrEmpty(so.FindProperty("adMobAndroidAppId").stringValue))
                so.FindProperty("adMobAndroidAppId").stringValue = TestAdMobAndroidAppId;
            // EDM уже в Assets (пришёл с Firebase). Иначе плагин поставил бы вторую копию
            // через Package Manager, и сборки EDM задвоились бы.
            so.FindProperty("enableExternalDependencyManager").boolValue = false;
            so.FindProperty("edmPackageDetected").boolValue = true;
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(settings);
            Debug.Log("[MobileContentSetup] AdMob: App ID " + so.FindProperty("adMobAndroidAppId").stringValue);
        }
    }
}
