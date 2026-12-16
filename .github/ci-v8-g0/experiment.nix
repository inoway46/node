# Fork-only experiment. Do not include in the PR.
{ tarDir }:
let
  pkgs = import (tarDir + "/tools/nix/pkgs.nix") { };
  ci = import (tarDir + "/tools/nix/ci-shell.nix");
  plain = (ci { }).v8Derivation;
  stdenv = pkgs.ccacheStdenv.override {
    extraConfig = ''
      export CCACHE_DIR=/nix/var/cache/v8-g0
      export CCACHE_BASEDIR="$NIX_BUILD_TOP"
      export CCACHE_MAXSIZE=5G CCACHE_COMPRESS=1 CCACHE_UMASK=000
      # Nix seeds the compiler with the output path, which differs by revision.
      export CCACHE_SLOPPINESS=random_seed
      test -w "$CCACHE_DIR" || exit 1
    '';
  };
  v8 = (plain.override { inherit stdenv; }).overrideAttrs (old: {
    NIX_CFLAGS_COMPILE = (old.NIX_CFLAGS_COMPILE or "") + " -g0";
    allowSubstitutes = false;
    preBuild = (old.preBuild or "") + ''
      echo "V8 flags $NIX_CFLAGS_COMPILE"
      v8_start=$SECONDS
    '';
    postBuild = (old.postBuild or "") + ''
      echo "V8_NINJA_SECONDS=$((SECONDS - v8_start))"
    '';
  });
in
{
  inherit (pkgs) ccache;
  inherit v8;
  node = ci {
    useSeparateDerivationForV8 = v8;
    ccache = pkgs.sccache;
  };
}
