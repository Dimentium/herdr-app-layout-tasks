# typed: strict
# frozen_string_literal: true

cask "herdr-own" do
  version "0.1.21+dk.1"
  sha256 "27c9e778c62daa8534931ceef5533c3762460204453a6e2757fc6b438089ed4e"

  url "https://github.com/Dimentium/herdr-app/releases/download/own-#{version}/Herdr-Own-#{version}-macos-arm64.zip"
  name "Herdr Own"
  desc "Build of herdr-app with web pages for mods and overlays over a tab"
  homepage "https://github.com/Dimentium/herdr-app"

  depends_on arch: :arm64
  depends_on :macos

  # The home folder needs no administrator, and the official Herdr.app stays where it is.
  app "Herdr Own.app", target: "#{Dir.home}/Applications/Herdr Own.app"

  # No `quit` and no `zap`: the bundle id and the settings are shared with the official app.
end
