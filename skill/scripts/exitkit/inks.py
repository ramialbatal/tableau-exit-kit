"""Tableau's own colours by the names a workbook uses for them.

From chartjs-plugin-colorschemes 0.4.0 (MIT licence, Akihiko Kusanagi). A
workbook that lists its colours is copied; these are for the rest.
"""

TABLEAU10 = (
    "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7",
    "#9c755f", "#bab0ac",
)
TABLEAU20 = (
    "#4e79a7", "#a0cbe8", "#f28e2b", "#ffbe7d", "#59a14f", "#8cd17d", "#b6992d", "#f1ce63",
    "#499894", "#86bcb6", "#e15759", "#ff9d9a", "#79706e", "#bab0ac", "#d37295", "#fabfd2",
    "#b07aa1", "#d4a6c8", "#9d7660", "#d7b5a6",
)

# A gradient's colours, from its low end to its high end.
RAMPS = {
    "blue_10_0": (
        "#b9ddf1", "#afd6ed", "#a5cfe9", "#9bc7e4", "#92c0df", "#89b8da", "#80b0d5", "#79aacf",
        "#72a3c9", "#6a9bc3", "#6394be", "#5b8cb8", "#5485b2", "#4e7fac", "#4878a6", "#437a9f",
        "#3d6a98", "#376491", "#305d8a", "#2a5783",
    ),
    "orange_10_0": (
        "#ffc685", "#fcbe75", "#f9b665", "#f7ae54", "#f5a645", "#f59c3c", "#f49234", "#f2882d",
        "#f07e27", "#ee7422", "#e96b20", "#e36420", "#db5e20", "#d25921", "#ca5422", "#c14f22",
        "#b84b23", "#af4623", "#a64122", "#9e3d22",
    ),
    "green_10_0": (
        "#b3e0a6", "#a5db96", "#98d687", "#8ed07f", "#85ca77", "#7dc370", "#75bc69", "#6eb663",
        "#67af5c", "#61a956", "#59a253", "#519c51", "#49964f", "#428f4d", "#398949", "#308344",
        "#2b7c40", "#27763d", "#256f3d", "#24693d",
    ),
    "red_10_0": (
        "#ffbeb2", "#feb4a6", "#fdab9b", "#fca290", "#fb9984", "#fa8f79", "#f9856e", "#f77b66",
        "#f5715d", "#f36754", "#f05c4d", "#ec5049", "#e74545", "#e13b42", "#da323f", "#d3293d",
        "#ca223c", "#c11a3b", "#b8163a", "#ae123a",
    ),
    "purple_10_0": (
        "#eec9e5", "#eac1df", "#e6b9d9", "#e0b2d2", "#daabcb", "#d5a4c4", "#cf9dbe", "#ca96b8",
        "#c48fb2", "#be89ac", "#b882a6", "#b27ba1", "#aa759d", "#a27099", "#9a6a96", "#926591",
        "#8c5f86", "#865986", "#81537f", "#7c4d79",
    ),
    "brown_10_0": (
        "#eedbbd", "#ecd2ad", "#ebc994", "#eac085", "#e8b777", "#e5ae6c", "#e2a562", "#de9d5a",
        "#d99455", "#d38c54", "#ce8451", "#c9784d", "#c47247", "#c16941", "#bd6036", "#b85636",
        "#b34d34", "#ad4433", "#a63d32", "#9f3632",
    ),
    "gray_10_0": (
        "#d5d5d5", "#cdcecd", "#c5c7c6", "#bcbfbe", "#b4b7b7", "#acb0b1", "#a4a9ab", "#9ca3a4",
        "#939c9e", "#8b9598", "#848e93", "#7c878d", "#758087", "#6e7a81", "#67737c", "#616c77",
        "#5b6570", "#555f6a", "#4f5864", "#49525e",
    ),
    "gray_warm_10_0": (
        "#dcd4d0", "#d4ccc8", "#cdc4c0", "#c5bdb9", "#beb6b2", "#b7afab", "#b0a7a4", "#a9a09d",
        "#a29996", "#9b938f", "#948c88", "#8d8481", "#867e7b", "#807774", "#79706e", "#736967",
        "#6c6260", "#665c51", "#5f5654", "#59504e",
    ),
    "blue_teal_10_0": (
        "#bce4d8", "#aedcd5", "#a1d5d2", "#95cecf", "#89c8cc", "#7ec1ca", "#72bac6", "#66b2c2",
        "#59acbe", "#4ba5ba", "#419eb6", "#3b96b2", "#358ead", "#3586a7", "#347ea1", "#32779b",
        "#316f96", "#2f6790", "#2d608a", "#2c5985",
    ),
    "orange_gold_10_0": (
        "#f4d166", "#f6c760", "#f8bc58", "#f8b252", "#f7a84a", "#f69e41", "#f49538", "#f38b2f",
        "#f28026", "#f0751e", "#eb6c1c", "#e4641e", "#de5d1f", "#d75521", "#cf4f22", "#c64a22",
        "#bc4623", "#b24223", "#a83e24", "#9e3a26",
    ),
    "green_gold_10_0": (
        "#f4d166", "#e3cd62", "#d3c95f", "#c3c55d", "#b2c25b", "#a3bd5a", "#93b958", "#84b457",
        "#76af56", "#67a956", "#5aa355", "#4f9e53", "#479751", "#40914f", "#3a8a4d", "#34844a",
        "#2d7d45", "#257740", "#1c713b", "#146c36",
    ),
    "red_gold_10_0": (
        "#f4d166", "#f5c75f", "#f6bc58", "#f7b254", "#f9a750", "#fa9d4f", "#fa9d4f", "#fb934d",
        "#f7894b", "#f47f4a", "#f0774a", "#eb6349", "#e66549", "#e15c48", "#dc5447", "#d64c45",
        "#d04344", "#ca3a42", "#c43141", "#bd273f", "#b71d3e",
    ),
    "orange_blue_diverging_10_0": (
        "#9e3d22", "#d45b21", "#f69035", "#d9d5c9", "#77acd3", "#4f81af", "#2b5c8a",
    ),
    "red_green_diverging_10_0": (
        "#a3123a", "#e33f43", "#f8816b", "#ced7c3", "#73ba67", "#44914e", "#24693d",
    ),
    "green_blue_diverging_10_0": (
        "#24693d", "#45934d", "#75bc69", "#c9dad2", "#77a9cf", "#4e7fab", "#2a5783",
    ),
    "red_blue_diverging_10_0": (
        "#a90c38", "#e03b42", "#f87f69", "#dfd4d1", "#7eaed3", "#5383af", "#2e5a87",
    ),
    "red_black_10_0": (
        "#ae123a", "#e33e43", "#f8816b", "#d9d9d9", "#a0a7a8", "#707c83", "#49525e",
    ),
    "red_black_diverging_10_0": (
        "#ae123a", "#e33e43", "#f8816b", "#d9d9d9", "#a0a7a8", "#707c83", "#49525e",
    ),
    "gold_purple_diverging_10_0": (
        "#ad9024", "#c1a33b", "#d4b95e", "#e3d8cf", "#d4a3c3", "#c189b0", "#ac7299",
    ),
    "red_green_gold_diverging_10_0": (
        "#be2a3e", "#e25f48", "#f88f4d", "#f4d166", "#90b960", "#4b9b5f", "#22763f",
    ),
    "sunrise_sunset_diverging_10_0": (
        "#33608c", "#9768a5", "#e7718a", "#f6ba57", "#ed7846", "#d54c45", "#b81840",
    ),
    "orange_blue_white_diverging_10_0": (
        "#9e3d22", "#e36621", "#fcad52", "#ffffff", "#95c5e1", "#5b8fbc", "#2b5c8a",
    ),
    "red_green_white_diverging_10_0": (
        "#ae123a", "#ee574d", "#fdac9e", "#ffffff", "#91d183", "#539e52", "#24693d",
    ),
    "green_blue_white_diverging_10_0": (
        "#24693d", "#529c51", "#8fd180", "#ffffff", "#95c1dd", "#598ab5", "#2a5783",
    ),
    "red_blue_white_diverging_10_0": (
        "#a90c38", "#ec534b", "#feaa9a", "#ffffff", "#9ac4e1", "#5c8db8", "#2e5a87",
    ),
    "red_black_white_diverging_10_0": (
        "#ae123a", "#ee574d", "#fdac9d", "#ffffff", "#bdc0bf", "#7d888d", "#49525e",
    ),
    "tableau-map-temperatur": (
        "#529985", "#6c9e6e", "#99b059", "#dbcf47", "#ebc24b", "#e3a14f", "#c26b51",
    ),
    "tableau-red-blue": (
        "#9c0824", "#bd1316", "#d11719", "#df513f", "#fc8375", "#cacaca", "#67add4", "#3a87b7",
        "#1c73b1", "#1c5998", "#26456e",
    ),
    "tableau-orange-blue": (
        "#7b3014", "#a33202", "#d74401", "#f06511", "#fd8938", "#fdab67", "#cacaca", "#7bc8e2",
        "#67add4", "#3a87b7", "#1c73b1", "#1c5998", "#26456e",
    ),
    "tableau-red-green": (
        "#9c0824", "#bd1316", "#d11719", "#df513f", "#fc8375", "#cacaca", "#a2c18f", "#69a761",
        "#2f8e41", "#1e7735", "#09622a",
    ),
}
