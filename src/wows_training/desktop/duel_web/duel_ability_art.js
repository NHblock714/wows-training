'use strict';

// The illustration follows the tabletop action. The small ribbon identifies
// the account feat, including individual stages of a collection.
const DuelAbilityArt = (() => {
  const scenes = new Set([
    'strike','strip','flank','mend','supply','salvage','reveal','veil','screen','ambush','rally',
    'ram','burn','revenge','last_stand','tutor','bulkhead','airstrike','truce'
  ]);
  const sceneAliases = {ram_survive:'ram', resupply:'supply', boost:'rally', suppress:'strike',
    fleet_screen:'screen', designate:'reveal', blockade:'rally'};
  const honors = {
    battle_frags:'击沉 8 艘', battle_planes:'击落 60 架', battle_xp:'经验 6,600',
    battle_damage:'伤害 40 万', battle_scouting:'侦察 40 万', ship_damage_114514:'伤害 114,514',
    ship_battles:'单舰 1 万场', draws:'平局 10 场', ramming:'冲撞 200 艘', bb_scouting:'侦察 20 万',
    high_tier_low_damage:'场均 ≤4,000', main_battery_accuracy:'主炮命中 60%',
    carrier_sub_share:'航潜占比 60%', low_tier_share:'低级占比 30%', avg_planes_killed:'场均击落 7 架',
    black_friday:'黑五舰 15 艘', azur_lane:'联动舰 10 艘', solo_warrior:'以一当十 ×10',
    tiger_59_trio:'三舰 · 59 场', devastating_strike:'毁灭打击 ×500', historical_detonation:'爆破手 ×50',
    submarine_free:'潜艇 0 场', low_account_damage:'场均 ≤3 万', black_storm_damage:'黑色风暴',
    solo_2k_winrate:'单排胜率 55%', ship_avg_200k:'场均 20 万', roussillon_78:'鲁西永 · 78 场',
    solo_2k:'单排 2,000 场', richthofen_12000:'里希特霍芬', credit_ship_trio:'三舰合计 300 场',
    arson_combo:'双纵火成就', numbers_top10:'五舰榜单前十', dreadnought_1000:'无人能挡 ×1,000',
    low_tier_avg_100k:'低级场均 10 万', yodo_100:'淀 · 100 场', die_hard_50:'不死鸟 ×50',
    sea_star_500:'海星 ×500', alabama_vl:'阿拉巴马 VL', christopher_colombo:'克里斯托弗',
    high_tier_submarines_all:'高级潜艇全收集', high_tier_carriers_all_40:'航母 15 艘',
    superships_all_80:'超舰全收集', essex_scouting:'埃塞克斯', incomparable_69:'无比 · 69 场',
    german_bb_tech:'德国战列舰', german_bb_mecklenburg:'梅克伦堡', hildebrand_38:'希尔布兰德',
    thunderer_kurfurst:'雷神与大选帝侯', unsinkable_10:'永不沉没 ×10', flesh_wound_200:'轻伤不下火线 ×200'
  };
  function caption(id) {
    if(honors[id])return honors[id];
    let match = /^account_age_(\d+)$/.exec(id);
    if(match)return '舰龄 '+match[1]+' 年';
    match = /^steel_(\d+)$/.exec(id);
    if(match)return '钢铁舰 '+match[1]+' 艘';
    if(id==='premium_all')return '加值舰 100%';
    match = /^premium_(\d+)(_pct)?$/.exec(id);
    return match?'加值舰 '+match[1]+(match[2]?'%':' 艘'):'';
  }
  function scene(effect, achievementId) {
    if(typeof achievementId==='string' && /^[a-z0-9_]+$/.test(achievementId))return 'ability_art/'+achievementId+'.webp';
    const key=sceneAliases[effect]||effect;
    return scenes.has(key)?'ability_art/'+key+'.webp':'';
  }
  const equipment = {
    smoke:'PCY006_SmokeGenerator', fuel_smoke:'PCY006_SmokeGeneratorOil',
    creeping_smoke:'PCY006_SmokeGeneratorCrawler', short_smoke:'PCY014_SmokeGenerator_Cycle_Premium',
    radar:'PCY020_RLSSearchPremium', hydro:'PCY016_SonarSearchPremium', torpedo:'ribbon_torpedo', torpedo_switch:'ribbon_torpedo',
    torpedo_reload:'PCY018_TorpedoReloaderPremium', gun_reload:'PCY021_MGReloader',
    engine_boost:'PCY015_SpeedBoosterPremium', repair_party:'PCY010_RegenCrewPremium',
    flight:'bomber_he', secondary:'ribbon_secondary_caliber', burst:'PCY022_ArtilleryBoosterPremium',
    precision_spotter:'PCY013_SpotterPremium', combat_instruction:'PCY022_ArtilleryBoosterPremium',
    weapon_mode:'PCY022_ArtilleryBoosterPremium',
    pooled_smoke_short:'PCY014_SmokeGenerator_Cycle_Premium', pooled_smoke_long:'PCY063_SmokeGeneratorPremium_TimeBased',
    specialized_repair:'PCY059_RegenCrewPremium_TimeBased', pooled_repair:'PCY059_RegenCrewPremium_TimeBased',
    timed_smoke:'PCY063_SmokeGeneratorPremium_TimeBased', timed_boost:'PCY064_SpeedBoosterPremium_TimeBased',
    timed_heal:'PCY059_RegenCrewPremium_TimeBased', timed_spotter:'PCY062_SpotterPremium_TimeBased',
    timed_gun_reload:'PCY067_ArtilleryBoosterPremium_TimeBased',
    auxiliary_support:'PXY103_ProtectionPremium',
    support_main:'PCY021_MGReloader', support_auxiliary:'PCY022_ArtilleryBoosterPremium', support_repair:'PCY010_RegenCrewPremium',
    dive:'PCY042_SubmarineFourthState', periscope:'PCY046_FastDeepRudders', hydrophone:'PCY045_Hydrophone',
    sub_surveillance:'PCY048_SubmarineLocator', sonar_ping:'ribbon_acoustic_hit', asw:'PCY044_DepthCharges',
    hull_dcp:'PCY001_CrashCrew', hull_fighter:'PCY038_FighterAuto', patrol:'PCY078_PlaneTacticalFighters',
    air_cooling:'PCY034_ForsageBooster', air_evade:'PCY081_ActiveManeuvering', air_dcp:'PCY085_SupportFireExtinguishing',
    air_repair:'PCY086_SupportHeal', air_smoke:'PCY049_PlaneSmokeGenerator',
    armor:'PXY103_ProtectionPremium', heavy_torpedo:'ribbon_torpedo', piercing:'ribbon_citadel',
    screening:'PCY016_SonarSearchPremium', disrupt:'PXY101_MindControlPremium'
  };
  const aircraft = {Fighter:'fighter_he', Dive:'bomber_he', Bomber:'torpedo_regular', Skip:'skip_he'};
  function nativeIcon(key) {
    // Source IDs come from our packaged game-data projection.
    return /^[A-Za-z][A-Za-z0-9_]*$/.test(key||'')?'<i class="kit-icon kit-'+key+'" aria-hidden="true"></i>':'';
  }
  function icon(a, card) {
    if(!a)return '';
    const effect=a.key==='signature'?card?.signature?.effect:a.effect||a.key;
    if(a.key==='signature'){
      const art=scene(effect);
      if(art)return '<i class="kit-scene" aria-hidden="true" style="background-image:url('+art+')"></i>';
    }
    if(effect==='squadron'){
      const wing=card?.squadrons?.find(group=>group.key===a.squadron);
      return nativeIcon(aircraft[wing?.kind]||'bomber_he');
    }
    if(a.key==='torpedo_switch')return '<span class="kit-ammo-switch" aria-hidden="true">'+nativeIcon(equipment.torpedo_switch)+'</span>';
    return nativeIcon(equipment[effect]||equipment[a.key]);
  }
  return {caption,scene,icon,nativeIcon};
})();
