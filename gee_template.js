// 黄河下游河道形态分析 · Earth Engine Code Editor
// 1. 登录有 Earth Engine 权限的项目，在 https://code.earthengine.google.com/ 中粘贴并运行。
// 2. 先留空 sceneId。查看 Console，在 Tasks 手动启动 CSV 导出。
//    影像清单的 id、date、cloud 可导入本地配流模块。日期和 time_bjt 均按北京时间。
// 3. 将入选行的完整 id 粘到 sceneId，保持传感器及筛选范围匹配，再运行。
//    检查预览后在 Tasks 手动启动单景 GeoTIFF 导出。每次运行最多创建一个任务。
// 4. 前后两期沿用同一 bbox 和 grid，必要时更换 sensor 及日期。输出值 0 非水、1 水、255 无效。
//    先用人工样区确定阈值，并核对两期流量、阴影、泥滩和有效覆盖。禁止把云区填成陆地。

var sensor = 'L8';       // L5、L7、L8、L9 或 S2，单次一种
var start = '2024-10-01';
var end = '2024-11-01';  // 含起日、不含止日，北京时间
var bbox = [115.132, 35.397, 115.237, 35.444];  // 西、南、东、北。高村—孙口局部样区
var cloudMax = 70;        // 整景或 Sentinel-2 瓦片云量上限（%）
var threshold = 0.0;      // MNDWI 严格大于阈值才划为水体
var sceneId = '';         // 使用本脚本生成的清单内完整 id，含数据集路径
var folder = 'YellowRiverGeoLab';

// 官方目录 https://developers.google.com/earth-engine/datasets/catalog/
// Landsat Collection 2 Tier 1 Level 2、COPERNICUS_S2_SR_HARMONIZED
var products = {
  L5: ['LANDSAT/LT05/C02/T1_L2', 'SR_B2', 'SR_B5'],
  L7: ['LANDSAT/LE07/C02/T1_L2', 'SR_B2', 'SR_B5'],
  L8: ['LANDSAT/LC08/C02/T1_L2', 'SR_B3', 'SR_B6'],
  L9: ['LANDSAT/LC09/C02/T1_L2', 'SR_B3', 'SR_B6'],
  S2: ['COPERNICUS/S2_SR_HARMONIZED', 'B3', 'B11']
};
var product = products[sensor];
if (!product || !product[0]) throw new Error('请核对传感器代码');
if (!(start < end && cloudMax >= 0 && cloudMax <= 100 &&
      threshold >= -1 && threshold <= 1 &&
      bbox[0] < bbox[2] && bbox[1] < bbox[3])) {
  throw new Error('请核对日期、云量、阈值和经纬度边界');
}
var grid = [30, 0, 0, 0, -30, 0]; // 30 m 固定格网，EPSG:32650
var crs = 'EPSG:32650';
var region = ee.Geometry.Rectangle(bbox, 'EPSG:4326', false);
var tz = 'Asia/Shanghai';
var s2 = sensor === 'S2';
var cloudKey = s2 ? 'CLOUDY_PIXEL_PERCENTAGE' : 'CLOUD_COVER';
var prefix = product[0] + '/';
var images = ee.ImageCollection(product[0]).filterBounds(region)
  .filterDate(ee.Date(start, tz), ee.Date(end, tz))
  .filter(ee.Filter.gte(cloudKey, 0))
  .filter(ee.Filter.lte(cloudKey, cloudMax));
if (sceneId) {
  if (sceneId.indexOf(prefix) !== 0 || !/^[A-Za-z0-9_-]+$/.test(sceneId.slice(prefix.length))) {
    throw new Error('请从清单复制与当前传感器匹配的完整影像 id');
  }
  images = images.filter(ee.Filter.eq('system:index', sceneId.slice(prefix.length)));
}

function metadata(raw) {
  var image = ee.Image(raw);
  var time = image.date();
  return ee.Feature(null, {
    id: ee.String(prefix).cat(ee.String(image.get('system:index'))),
    date: time.format('yyyy-MM-dd', tz),
    time_bjt: time.format('yyyy-MM-dd HH:mm:ss', tz),
    time_utc: time.format('yyyy-MM-dd HH:mm:ss', 'UTC'),
    cloud: image.get(cloudKey),
    sensor: sensor,
    source: product[0]
  });
}

function indexImage(image) {
  var bands = image.select([product[1], product[2]], ['green', 'swir']);
  var clear;
  if (s2) {
    // 保留 SCL 4 植被、5 裸土、6 水域；低置信度及暗区保守标为无效。
    var scl = image.select('SCL');
    clear = scl.gte(4).and(scl.lte(6));
    bands = bands.multiply(0.0001);
  } else {
    // QA_PIXEL 第0～5位标记填充值、膨胀云、卷云（L5/7未用）、云、阴影和雪。
    // QA_RADSAT 过滤波段饱和及缺行等情况，L7 条带缺测保留为空。
    clear = image.select('QA_PIXEL').bitwiseAnd(63).eq(0)
      .and(image.select('QA_RADSAT').eq(0));
    bands = bands.multiply(0.0000275).add(-0.2);
  }
  var green = bands.select('green');
  var swir = bands.select('swir');
  var den = green.add(swir);
  // 与本地指数模块共用非负反射率和正分母约束，低反射率像元需回查原图。
  var valid = clear.and(green.gte(0)).and(swir.gte(0)).and(den.gt(0));
  return green.subtract(swir).divide(den).updateMask(valid).rename('MNDWI');
}

Map.centerObject(region, 11);
Map.addLayer(region, {color: '999999'}, '研究范围', false);
images.size().evaluate(function(n, error) {
  if (error) {
    print('查询失败，请核对项目权限及检索条件', error);
    return;
  }
  if (!n) {
    print('没有匹配景，请检查影像 id、传感器、日期、样区和云量上限。');
    return;
  }
  if (!sceneId) {
    if (n > 500) {
      print('匹配景数超过500，请分时段或缩小样区后运行。匹配数量', n);
      return;
    }
    var scenes = ee.FeatureCollection(images.sort('system:time_start').toList(n).map(metadata));
    print('候选影像数量', n);
    print('前20条记录，完整清单请导出 CSV', scenes.limit(20));
    Export.table.toDrive({
      collection: scenes, folder: folder, fileFormat: 'CSV',
      description: 'YR_' + sensor + '_' + start + '_' + end,
      selectors: ['id', 'date', 'time_bjt', 'time_utc', 'cloud', 'sensor', 'source']
    });
    return;
  }
  var img = ee.Image(images.first());
  var index = indexImage(img).clip(region);
  var water = index.gt(threshold).rename('water').toUint8();
  print('选定单景', metadata(img));
  print('MNDWI 阈值', threshold);
  Map.addLayer(index, {min: -0.6, max: 0.6, palette: ['bb753c', 'f4f1df', '08668d']}, 'MNDWI', false);
  Map.addLayer(water, {min: 0, max: 1, palette: ['f4f1df', '08668d']}, '水体分类');
  var level = String(threshold).replace('-', 'm').replace('.', 'p');
  Export.image.toDrive({
    image: water.unmask({value: 255, sameFootprint: false}).toUint8(),
    description: 'YR_' + sensor + '_' + sceneId.slice(prefix.length) + '_T' + level,
    folder: folder, region: region, crs: crs, crsTransform: grid,
    fileFormat: 'GeoTIFF', formatOptions: {noData: 255}, maxPixels: 1e8
  });
});
